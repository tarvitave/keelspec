"""``keelspec ui``: the data behind each page, and the server's guards (token, Host
header, approvals only on a loopback address)."""
from __future__ import annotations

import http.client
import json
import pathlib
import shutil
import threading

import pytest

from keelspec.cli import _build_parser
from keelspec.config import load_config
from keelspec.runtime import approvals
from keelspec.runtime.bundle import load_bundle
from keelspec.runtime.fixtures import FixtureExecutor
from keelspec.runtime.router_client import RuntimeSettings
from keelspec.runtime.simulate import ScriptedModel
from keelspec.runtime.workflow import run_workflow
from keelspec.ui import Product, make_handler

EXAMPLE = pathlib.Path(__file__).resolve().parent.parent / "examples" / "payments-exceptions"
REPAIR = {"choice": "repair", "field": "creditor.account", "new_value": "DE89370400440532013000"}


class Router:
    def __init__(self, bundle):
        self.scripted = ScriptedModel(bundle, "AGENT-payment-exceptions")

    def chat(self, messages, tools, **kw):
        if not tools and any(str(m.get("content", "")).startswith("Decide this step")
                             for m in messages):
            return self.scripted._reply({"role": "assistant", "content": json.dumps(REPAIR)})
        return self.scripted.chat(messages, tools, **kw)


@pytest.fixture()
def project(tmp_path):
    root = tmp_path / "ex"
    shutil.copytree(EXAMPLE, root, ignore=shutil.ignore_patterns("__pycache__", ".keelspec"))
    bundle, prov = load_bundle(load_config(root / "product.config.yaml"), root,
                               ignore=("PAC-076",))
    scn = next(s for s in bundle["scenarios"] if s["id"] == "SCN-wf-repair-approved")
    run_workflow(bundle, prov, "WF-payment-exception", {"case_id": "88121"},
                 run_id="wf-00000000000a", root=root, router=Router(bundle),
                 executor=FixtureExecutor(scn["fixtures"]), settings=RuntimeSettings(),
                 prices={})
    return root


@pytest.fixture()
def product(project):
    return Product("product.config.yaml", project)


# ── the data ─────────────────────────────────────────────────────────────────
def test_overview_reports_the_gate_and_whats_waiting(product):
    o = product.overview()
    assert o["gate"]["result"] == "pass"
    assert o["counts"]["workflows"] == 1
    assert o["pending"] == 1
    assert o["runs"] >= 2                     # the workflow run and its agent run


def test_workflows_mark_the_step_that_moves_money(product):
    wf = product.workflows()["workflows"][0]
    money = {s["id"]: s["_money"] for s in wf["steps"]}
    assert money["apply-repair"] and "propose_repair" in money["apply-repair"]
    assert not money["lookup"]


def test_runs_list_workflow_runs_and_the_agent_runs_inside_them(product):
    rows = product.runs()["runs"]
    wf = next(r for r in rows if r["kind"] == "workflow")
    assert wf["run_id"] == "wf-00000000000a" and wf["outcome"] == "awaiting_approval"
    assert any(r["kind"] == "agent" and r["inside_workflow"] for r in rows)


def test_a_workflow_run_carries_its_agent_runs(product):
    rec = product.run("wf-00000000000a")
    assert rec["kind"] == "workflow"
    assert rec["agent_runs"] and all("steps" in a for a in rec["agent_runs"].values())
    assert product.run("../etc")["error"]


def test_approve_from_the_ui_signs_the_request_and_says_how_to_resume(product):
    pending = product.approvals()["pending"]
    assert len(pending) == 1
    req = pending[0]
    out = product.decide(req["run_id"], req["step"], "approve", "Dana Ops")
    assert out["status"] == "approved" and out["approved_by"] == "Dana Ops"
    assert out["next"] == f"keelspec run --resume {req['run_id']}"
    assert product.approvals()["pending"] == []
    assert product.approvals()["decided"][0]["approved_by"] == "Dana Ops"
    with pytest.raises(ValueError, match="already approved"):
        product.decide(req["run_id"], req["step"], "reject", "Dana Ops")


def test_decide_refuses_bad_input(product):
    req = product.approvals()["pending"][0]
    with pytest.raises(ValueError, match="needs a name"):
        product.decide(req["run_id"], req["step"], "approve", "  ")
    with pytest.raises(ValueError):
        product.decide(req["run_id"], "6", "approve", "x")
    with pytest.raises(ValueError):
        product.decide("../x", req["step"], "approve", "x")
    with pytest.raises(ValueError):
        product.decide(req["run_id"], req["step"], "maybe", "x")


def test_inventory_and_evidence(product):
    assert product.inventory()["agents"][0]["id"] == "AGENT-payment-exceptions"
    assert product.evidence() == {"records": []}


# ── the server ───────────────────────────────────────────────────────────────
def _serve(product, can_decide=True):
    from http.server import ThreadingHTTPServer
    token = "t0ken"
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(product, token, set(), can_decide))
    port = server.server_address[1]
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"} if can_decide else None
    server.RequestHandlerClass = make_handler(product, token, hosts, can_decide)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, port, token


def _req(port, method, path, token=None, body=None, host=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    headers = {"Host": host or f"127.0.0.1:{port}"}
    if token:
        headers["X-KeelSpec-Token"] = token
    if body is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(body)
    c.request(method, path, body=body, headers=headers)
    r = c.getresponse()
    data = r.read()
    return r.status, dict(r.getheaders()), data


def test_the_page_carries_the_token_and_a_strict_policy(product):
    server, port, token = _serve(product)
    try:
        status, headers, body = _req(port, "GET", "/")
        assert status == 200 and token.encode() in body
        assert "script-src 'self'" in headers["Content-Security-Policy"]
        assert _req(port, "GET", "/ui.js")[0] == 200
    finally:
        server.shutdown()


def test_the_api_needs_the_token_and_the_right_host(product):
    server, port, token = _serve(product)
    try:
        assert _req(port, "GET", "/api/overview")[0] == 403
        assert _req(port, "GET", "/api/overview", token, host="evil.example:80")[0] == 421
        status, _, body = _req(port, "GET", "/api/overview", token)
        assert status == 200 and json.loads(body)["pending"] == 1
    finally:
        server.shutdown()


def test_approving_over_http(product):
    server, port, token = _serve(product)
    try:
        req = product.approvals()["pending"][0]
        body = {"run_id": req["run_id"], "step": req["step"], "decision": "reject", "by": "Ops"}
        assert _req(port, "POST", "/api/approvals/decide", None, body)[0] == 403
        status, _, out = _req(port, "POST", "/api/approvals/decide", token, body)
        assert status == 200 and json.loads(out)["status"] == "rejected"
        assert _req(port, "POST", "/api/approvals/decide", token, body)[0] == 409
    finally:
        server.shutdown()


def test_a_network_bind_is_read_only(product):
    server, port, token = _serve(product, can_decide=False)
    try:
        req = product.approvals()["pending"][0]
        body = {"run_id": req["run_id"], "step": req["step"], "decision": "approve", "by": "x"}
        status, _, out = _req(port, "POST", "/api/approvals/decide", token, body)
        assert status == 403 and "local session" in json.loads(out)["error"]
        assert product.approvals()["pending"]             # nothing was signed
        assert _req(port, "GET", "/api/runs", token)[0] == 200
    finally:
        server.shutdown()


def test_the_cli_knows_the_command():
    args = _build_parser().parse_args(["ui", "--port", "9999"])
    assert args.cmd == "ui" and args.port == 9999 and args.host == "127.0.0.1"


def test_the_line_page_reads_the_ledger_and_orchestrator_runs(product, project):
    runs = project / ".keelspec" / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    (runs / "FEAT-x-20261201T000000Z.json").write_text(json.dumps({
        "feature": "FEAT-x", "status": "proposed", "risk": {"tier": "light"},
        "change": {"files": {"src/a.py": {}}, "added": 3, "removed": 1,
                   "review": {"escalations": []}},
        "approval": {"route": "ai", "approver": {"approve": True, "reasoning": "tiny"}}}))
    (project / ".keelspec" / "ledger.json").write_text(json.dumps({"features": {
        "FEAT-x": {"status": "proposed", "approval": "ai"},
        "FEAT-y": {"status": "proposed", "approval": "human"}}}))
    out = product.line()
    assert out["awaiting_review"] == ["FEAT-y"]
    row = out["runs"][0]
    assert row["route"] == "ai" and row["lines"] == 4 and row["approver"] == "tiny"


def test_the_inbox_shows_the_arguments_a_tool_lists(product, project):
    """FEAT-approval-summary: a request with a summary carries a line for people."""
    approvals.request(project, "RUN-summary", "AGENT-payment-exceptions", 1,
                      "TOOL-case-management", "release_funds", ["POL-x"], ["ops"],
                      {"shown": {"case_id": "88121", "amount_minor": 500}})
    req = next(r for r in product.approvals()["pending"] if r["run_id"] == "RUN-summary")
    assert req["summary_text"] == "case_id=88121, amount_minor=500"
