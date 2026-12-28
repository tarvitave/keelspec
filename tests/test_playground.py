"""The keelspec.com playground (site/playground): the edit allowlist, the budget
ceilings, a run that pauses for approval and resumes, and the service's gate,
limits and session isolation.

Offline: a stand-in router plays the model. The service tests need FastAPI, which
the site's image has and the core install does not, so they skip without it.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import shutil
import sys

import pytest

from keelspec.config import load_config
from keelspec.runtime.bundle import load_bundle
from keelspec.runtime.fixtures import FixtureExecutor
from keelspec.runtime.router_client import RuntimeSettings
from keelspec.runtime.simulate import ScriptedModel

REPO = pathlib.Path(__file__).resolve().parent.parent
EXAMPLE = REPO / "examples" / "payments-exceptions"
sys.path.insert(0, str(REPO / "site" / "playground"))

import worker

REPAIR = {"choice": "repair", "field": "creditor.account", "new_value": "DE89370400440532013000"}


class Router:
    def __init__(self, bundle: dict, decision: dict):
        self.scripted = ScriptedModel(bundle, "AGENT-payment-exceptions")
        self.decision = decision

    def chat(self, messages, tools, **kw):
        if not tools and any(str(m.get("content", "")).startswith("Decide this step")
                             for m in messages):
            return self.scripted._reply({"role": "assistant",
                                         "content": json.dumps(self.decision)})
        return self.scripted.chat(messages, tools, **kw)


@pytest.fixture()
def project(tmp_path):
    root = tmp_path / "ex"
    shutil.copytree(EXAMPLE, root, ignore=shutil.ignore_patterns("__pycache__", ".keelspec"))
    return root


def _offline(project, scenario="SCN-wf-repair-approved"):
    bundle, _ = load_bundle(load_config(project / "product.config.yaml"), project,
                            ignore=("PAC-076",))
    fixtures = next(s for s in bundle["scenarios"] if s["id"] == scenario)["fixtures"]
    return {"router": Router(bundle, REPAIR), "executor": FixtureExecutor(fixtures),
            "settings": RuntimeSettings()}


# ── the worker ───────────────────────────────────────────────────────────────
def test_a_live_run_pauses_for_the_visitor_and_resumes_on_approval(project):
    kw = _offline(project)
    rec = worker.run(project, "wf-0123456789ab", "88121", **kw)
    assert rec["outcome"] == "awaiting_approval"
    status = worker.status(project, "wf-0123456789ab")
    assert [p["step"] for p in status["pending"]]
    pending = status["pending"][0]

    worker.decide(project, pending["approval_run"], pending["step"], "approve")
    rec = worker.run(project, "wf-0123456789ab", "", resume=True, **kw)
    assert rec["outcome"] == "completed"
    assert rec["path"][-2:] == ["apply-repair", "done"]
    assert worker.status(project, "wf-0123456789ab")["pending"] == []


def test_a_rejection_takes_the_rejected_route(project):
    kw = _offline(project)
    worker.run(project, "wf-0123456789ac", "88121", **kw)
    pending = worker.status(project, "wf-0123456789ac")["pending"][0]
    worker.decide(project, pending["approval_run"], pending["step"], "reject")
    rec = worker.run(project, "wf-0123456789ac", "", resume=True, **kw)
    assert "apply-repair" not in rec["path"]
    assert "escalate" in rec["path"]


def test_budgets_are_clamped_to_the_playground_ceiling():
    bundle = {"agents": [{"id": "A", "budgets": {"max_steps": 500, "max_cost_usd": 40}},
                         {"id": "B", "budgets": {"max_steps": 5}}],
              "workflows": [{"id": worker.WORKFLOW, "steps": [
                  {"id": "x", "kind": "agent", "max_visits": 99}]}]}
    assert worker.clamp(bundle) is None
    a, b = bundle["agents"]
    assert a["budgets"]["max_steps"] == 20 and a["budgets"]["max_cost_usd"] == 0.50
    assert b["budgets"]["max_steps"] == 5               # lower stays lower
    assert b["budgets"]["max_cost_usd"] == 0.50         # missing gets the ceiling
    assert bundle["workflows"][0]["steps"][0]["max_visits"] == worker.MAX_VISITS


def test_a_live_run_is_not_sent_as_critical():
    """Synthetic data and no money: a live run must not ask FifeRouter for the
    in-infrastructure models that critical work is pinned to."""
    bundle = {"agents": [{"id": "A", "criticality": "high"}, {"id": "B", "criticality": "low"}],
              "workflows": [{"id": worker.WORKFLOW, "criticality": "high", "steps": []}]}
    assert worker.clamp(bundle) is None
    assert [a["criticality"] for a in bundle["agents"]] == ["medium", "low"]
    # A decision step calls the model with the workflow's criticality.
    assert bundle["workflows"][0]["criticality"] == "medium"


def test_a_workflow_with_too_many_agent_steps_is_refused():
    steps = [{"id": f"s{i}", "kind": "agent"} for i in range(worker.MAX_AGENT_STEPS + 1)]
    bundle = {"agents": [], "workflows": [{"id": worker.WORKFLOW, "steps": steps}]}
    assert "at most" in worker.clamp(bundle)


def test_an_invalid_spec_is_refused_with_a_record(project):
    agent = project / "product" / "agents" / "AGENT-payment-exceptions.md"
    agent.write_text(agent.read_text(encoding="utf-8").replace(
        "criticality: high", "criticality: bogus"), encoding="utf-8")
    rec = worker.run(project, "wf-0123456789ad", "88121", **_offline_router_only())
    assert rec["outcome"] == "refused:invalid_spec"
    assert worker.status(project, "wf-0123456789ad")["outcome"] == "refused:invalid_spec"


def _offline_router_only():
    return {"router": object(), "executor": object(), "settings": RuntimeSettings()}


def test_validate_and_simulate_report_as_json(project):
    assert worker.validate(project)["result"] == "pass"
    sim = worker.simulate(project)
    assert sim["results"] and all(r["passed"] for r in sim["results"])
    assert worker.workflow(project)["workflow"]["id"] == worker.WORKFLOW


# ── the service ──────────────────────────────────────────────────────────────
needs_fastapi = pytest.mark.skipif(importlib.util.find_spec("fastapi") is None,
                                   reason="the playground service needs FastAPI")


@pytest.fixture()
def play(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYGROUND_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("PLAYGROUND_EXAMPLE", str(EXAMPLE))
    monkeypatch.setenv("PYTHONPATH", str(REPO))     # the image installs keelspec
    sys.modules.pop("play", None)
    import play as mod
    started = []
    monkeypatch.setattr(mod, "start_worker", lambda root, run_id, argv: started.append(argv))
    mod.started = started
    return mod


def _client(mod, email="", ip="iphash"):
    from fastapi.testclient import TestClient
    c = TestClient(mod.app, base_url="https://testserver")
    c.headers.update({"x-play-ip": ip, **({"x-play-email": email} if email else {})})
    assert c.post("/api/play/session").status_code == 200
    return c


@needs_fastapi
def test_check_edit_allows_only_the_four_kinds():
    sys.modules.pop("play", None)
    import play as mod
    ok = "---\nid: POL-x\n---\nbody\n"
    assert mod.check_edit("product/policies/POL-x.md", ok) is None
    for path in ("product/tools/TOOL-x.md", "product.config.yaml",
                 "product/policies/../tools/TOOL-x.md", "servers/case_management/server.py",
                 "product/policies/AGENT-x.md", "/etc/passwd", "product/policies/POL-x.py"):
        assert mod.check_edit(path, ok), path
    assert "match the file name" in mod.check_edit("product/policies/POL-y.md", ok)
    assert "YAML" in mod.check_edit("product/policies/POL-x.md", "---\nid: [\n---\n")
    assert "KB" in mod.check_edit("product/policies/POL-x.md", ok + "x" * 40_000)


@needs_fastapi
def test_tool_files_cannot_be_edited_through_the_service(play):
    c = _client(play)
    r = c.put("/api/play/files", json={"path": "product/tools/TOOL-case-management.md",
                                       "text": "---\nid: TOOL-case-management\n---\n"})
    assert r.status_code == 422
    paths = {f["path"]: f["editable"] for f in c.get("/api/play/files").json()["files"]}
    assert paths["product/tools/TOOL-case-management.md"] is False
    assert paths["product/policies/POL-allow-reads.md"] is True


@needs_fastapi
def test_sessions_are_isolated(play):
    a, b = _client(play), _client(play)
    text = "---\nid: POL-mine\ntitle: mine\n---\n"
    assert a.put("/api/play/files", json={"path": "product/policies/POL-mine.md",
                                          "text": text}).status_code == 200
    assert any(f["path"].endswith("POL-mine.md") for f in a.get("/api/play/files").json()["files"])
    assert not any(f["path"].endswith("POL-mine.md")
                   for f in b.get("/api/play/files").json()["files"])


@needs_fastapi
def test_no_session_no_access(play):
    from fastapi.testclient import TestClient
    c = TestClient(play.app, base_url="https://testserver")
    assert c.get("/api/play/files").status_code == 401
    c.cookies.set("play_sid", "../../etc")
    assert c.get("/api/play/files").status_code == 401


@needs_fastapi
def test_running_needs_the_model_key_an_email_and_a_known_case(play, monkeypatch):
    c = _client(play)
    assert c.post("/api/play/run", json={"case_id": "88121"}).status_code == 503
    monkeypatch.setattr(play, "RUN_ENABLED", True)
    assert c.post("/api/play/run", json={"case_id": "88121"}).json()["detail"] == "email_required"
    c = _client(play, email="emailhash")
    assert c.post("/api/play/run", json={"case_id": "99999"}).status_code == 422
    r = c.post("/api/play/run", json={"case_id": "88121"})
    assert r.status_code == 200 and r.json()["run_id"].startswith("wf-")
    assert play.started[0][0] == "run"


@needs_fastapi
def test_runs_are_limited_per_day_by_email_and_by_ip(play, monkeypatch):
    monkeypatch.setattr(play, "RUN_ENABLED", True)
    c = _client(play, email="e1", ip="same-ip")
    for _ in range(play.RUNS_PER_DAY):
        assert c.post("/api/play/run", json={"case_id": "88121"}).status_code == 200
    assert c.post("/api/play/run", json={"case_id": "88121"}).status_code == 429
    # a new address from the same IP does not get more runs
    d = _client(play, email="e2", ip="same-ip")
    assert d.post("/api/play/run", json={"case_id": "88121"}).status_code == 429


@needs_fastapi
def test_validate_through_the_service(play):
    c = _client(play)
    assert c.post("/api/play/validate").json()["result"] == "pass"


# ── the factory tab ──────────────────────────────────────────────────────────
def _factory_demo():
    sys.path.insert(0, str(REPO / "examples" / "factory-demo"))
    import factory_demo
    return factory_demo


def test_factory_settings_are_values_never_commands():
    fd = _factory_demo()
    settings, errors = fd.check({})
    assert errors == [] and settings == fd.DEFAULTS
    _, errors = fd.check({"escalate": ["../etc/**"], "risk": {"FEAT-x": "low"},
                          "max_diff_lines": True, "approver": "maybe", "checks": "rm -rf /"})
    assert len(errors) == 5
    assert fd.check({"escalate": ["a;b"]})[1] and fd.check({"escalate": ["x"] * 7})[1]
    # the config is written here, and its commands are fixed whatever the settings
    text = fd.config_text(fd.check({"escalate": ["infra/**"], "ai_approval": False})[0])
    assert 'paths: ["infra/**"]' in text and "ai_approval: false" in text
    assert "fast: python -m compileall -q src" in text


@needs_fastapi
def test_factory_runs_the_line_through_the_service(play):
    c = _client(play)
    r = c.post("/api/play/factory", json={"settings": {}})
    assert r.status_code == 200, r.text
    out = r.json()
    routes = {f["feature"]: f["route"] for f in out["features"]}
    assert routes == {"FEAT-copy-fix": "ai", "FEAT-fx-rounding": "human",
                      "FEAT-card-limits": "human"}
    assert out["merge_check"]["ok"] is True
    assert out["tamper"]["ok"] is False
    assert "changed after approval" in " ".join(out["tamper"]["reasons"])
    assert out["runs_left"] == play.FACTORY_PER_DAY - 1
    # no temporary directory leaks into what the page shows
    assert "keelspec-factory-demo-" not in json.dumps(out["transcript"])


@needs_fastapi
def test_factory_refuses_bad_settings_and_is_limited(play, monkeypatch):
    c = _client(play)
    r = c.post("/api/play/factory", json={"settings": {"escalate": ["../x"]}})
    assert r.status_code == 422 and "escalate" in r.json()["detail"]
    while play._factory_slots.acquire(blocking=False):
        pass
    assert c.post("/api/play/factory", json={"settings": {}}).status_code == 503
    monkeypatch.setattr(play, "FACTORY_PER_DAY", 1)
    assert c.post("/api/play/factory", json={"settings": {}}).status_code == 429


def test_the_factory_demo_is_found_where_the_image_puts_the_worker(monkeypatch, tmp_path):
    """In the image the worker is /app/worker.py: no grandparent directory. Looking
    for the repository's copy must not crash before /app/factory-demo is tried."""
    image = tmp_path / "factory-demo"
    image.mkdir()
    (image / "factory_demo.py").write_text("")
    monkeypatch.setattr(worker, "__file__", "/worker.py")
    monkeypatch.setenv("PLAYGROUND_FACTORY", str(image))
    assert worker._factory_dir() == image
    monkeypatch.delenv("PLAYGROUND_FACTORY")
    if not pathlib.Path("/app/factory-demo/factory_demo.py").exists():
        with pytest.raises(FileNotFoundError):
            worker._factory_dir()
