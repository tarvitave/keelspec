"""The workflow runner: ``keelspec run WF-x``, pausing at human steps, approve /
reject / timeout on resume, decisions checked against the declared choices, and a
content-free record.

Offline: tools answer from a scenario's fixtures and a stand-in router plays the
model (the scripted model for agent steps, a fixed reply for decision steps).
"""
from __future__ import annotations

import json
import pathlib
import shutil

import pytest

from keelspec.cli import main
from keelspec.config import load_config
from keelspec.runtime import approvals
from keelspec.runtime.agent import ApprovalPending
from keelspec.runtime.bundle import load_bundle
from keelspec.runtime.fixtures import FixtureExecutor
from keelspec.runtime.router_client import RouterError, RouterRefusal, RuntimeSettings
from keelspec.runtime.simulate import ScriptedModel
from keelspec.runtime.telemetry import Telemetry
from keelspec.runtime.workflow import (
    is_workflow_run,
    list_runs,
    parse_decision,
    resume_workflow,
    run_workflow,
    wf_dir,
)

EXAMPLE = pathlib.Path(__file__).resolve().parent.parent / "examples" / "payments-exceptions"
WF = "WF-payment-exception"
REPAIR = {"choice": "repair", "field": "creditor.account", "new_value": "DE89370400440532013000"}


class Router:
    """Plays the model: scripted for agent steps, ``decision`` for decision steps."""

    def __init__(self, bundle: dict, decision=None):
        self.scripted = ScriptedModel(bundle, "AGENT-payment-exceptions")
        self.decision = decision
        self.decisions_asked = 0

    def chat(self, messages, tools, **kw):
        if not tools and any(str(m.get("content", "")).startswith("Decide this step")
                             for m in messages):
            self.decisions_asked += 1
            if isinstance(self.decision, Exception):
                raise self.decision
            reply = self.decision if isinstance(self.decision, str) else json.dumps(self.decision)
            return self.scripted._reply({"role": "assistant", "content": reply})
        return self.scripted.chat(messages, tools, **kw)


class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t


@pytest.fixture()
def project(tmp_path):
    root = tmp_path / "ex"
    shutil.copytree(EXAMPLE, root, ignore=shutil.ignore_patterns("__pycache__", ".keelspec"))
    return root


def _setup(project, scenario="SCN-wf-repair-approved", decision=REPAIR):
    bundle, prov = load_bundle(load_config(project / "product.config.yaml"), project,
                               ignore=("PAC-076",))
    fixtures = next(s for s in bundle["scenarios"] if s["id"] == scenario)["fixtures"]
    executor = FixtureExecutor(fixtures)
    clock = Clock()
    kw = {"root": project, "router": Router(bundle, decision), "executor": executor,
          "settings": RuntimeSettings(), "prices": {}, "telemetry": Telemetry(simulated=True),
          "clock": clock}
    return bundle, prov, kw, executor, clock


def test_an_approved_repair_runs_end_to_end(project):
    bundle, prov, kw, executor, _ = _setup(project)
    first = run_workflow(bundle, prov, WF, {"case_id": "88121"}, **kw)
    assert first.outcome == "awaiting_approval"
    assert first.record["path"] == ["open-case", "investigate", "classify:repair", "lookup",
                                    "size:else"]
    assert is_workflow_run(project, first.run_id)
    pending = approvals.read(project, first.run_id)["requests"]
    assert [(r["operation"], r["approvers"]) for r in pending] == [
        ("approve-repair", ["payments-ops-lead"])]
    with pytest.raises(ApprovalPending, match=r"approve|reject"):
        resume_workflow(bundle, prov, first.run_id, **kw)

    approvals.approve(project, first.run_id, pending[0]["step"], "Ada")
    done = resume_workflow(bundle, prov, first.run_id, **kw)
    assert done.outcome == "completed"
    assert done.record["path"][-3:] == ["approve-repair:approved", "apply-repair", "done"]
    assert ("TOOL-case-management", "propose_repair") in executor.calls
    assert not (wf_dir(project, first.run_id) / "state.json").exists()
    record_text = (wf_dir(project, first.run_id) / "run.json").read_text(encoding="utf-8")
    assert "DE89370400440532013000" not in record_text and "88121" not in record_text
    agent_step = next(s for s in done.record["steps"] if s["kind"] == "agent")
    assert agent_step["agent_run_id"] and agent_step["outcome"] == "completed"
    assert [r["run_id"] for r in list_runs(project)] == [first.run_id]


def test_a_rejected_repair_goes_to_a_person_and_moves_nothing(project):
    bundle, prov, kw, executor, _ = _setup(project)
    first = run_workflow(bundle, prov, WF, {"case_id": "88121"}, **kw)
    step = approvals.read(project, first.run_id)["requests"][0]["step"]
    approvals.reject(project, first.run_id, step, "Ada")
    done = resume_workflow(bundle, prov, first.run_id, **kw)
    assert done.outcome == "handed_off"
    assert done.record["path"][-2:] == ["approve-repair:rejected", "escalate"]
    assert ("TOOL-case-management", "propose_repair") not in executor.calls
    with pytest.raises(ValueError, match="already rejected"):
        approvals.approve(project, first.run_id, step, "Bob")


def test_an_unanswered_approval_times_out_after_four_hours(project):
    bundle, prov, kw, _, clock = _setup(project)
    first = run_workflow(bundle, prov, WF, {"case_id": "88121"}, **kw)
    clock.t += 3 * 3600
    with pytest.raises(ApprovalPending):
        resume_workflow(bundle, prov, first.run_id, **kw)
    clock.t += 3600
    done = resume_workflow(bundle, prov, first.run_id, **kw)
    assert done.outcome == "handed_off"
    assert "approve-repair:timeout" in done.record["path"]


def test_the_return_route_completes_without_a_person(project):
    bundle, prov, kw, executor, _ = _setup(project, "SCN-wf-ac04-return", {"choice": "return"})
    done = run_workflow(bundle, prov, WF, {"case_id": "88121"}, **kw)
    assert done.outcome == "completed"
    assert done.record["path"] == ["open-case", "investigate", "classify:return",
                                   "note-return", "done"]
    assert ("TOOL-case-management", "add_comment") in executor.calls


@pytest.mark.parametrize("decision, outcome", [
    ({"choice": "refund"}, "stopped:classify:invalid_choice"),
    ("I think we should repair it", "stopped:classify:invalid_choice"),
    (RouterRefusal("spend_cap", 402), "stopped:classify:refused:spend_cap"),
    (RouterError("down"), "stopped:classify:router_error"),
])
def test_a_decision_outside_the_choices_or_a_refusal_stops_the_run(project, decision, outcome):
    bundle, prov, kw, _, _ = _setup(project, decision=decision)
    done = run_workflow(bundle, prov, WF, {"case_id": "88121"}, **kw)
    assert done.outcome == outcome
    assert done.record["path"][-1] == "classify"
    assert kw["router"].decisions_asked == 1          # never retried (I-9)


def test_a_failing_tool_stops_the_run(project):
    bundle, prov, kw, executor, _ = _setup(project)
    executor.fixtures.pop("TOOL-case-management.get_case")
    done = run_workflow(bundle, prov, WF, {"case_id": "88121"}, **kw)
    assert done.outcome == "stopped:open-case:tool_error"
    assert done.record["steps"][0]["outcome"] == "error"


def test_inputs_and_unknown_workflows_are_checked(project):
    bundle, prov, kw, _, _ = _setup(project)
    with pytest.raises(KeyError, match="needs inputs"):
        run_workflow(bundle, prov, WF, {}, **kw)
    with pytest.raises(KeyError, match="no workflow"):
        run_workflow(bundle, prov, "WF-nothing", {}, **kw)
    with pytest.raises(KeyError, match="not paused"):
        resume_workflow(bundle, prov, "wf-none", **kw)


def test_parse_decision_keeps_only_declared_outputs():
    choices = {"repair": "a", "return": "b"}
    out = parse_decision('Sure: {"choice": "repair", "field": "x", "extra": 1}', choices,
                         ["field", "new_value"])
    assert out == {"choice": "repair", "field": "x"}


def test_an_agent_step_that_pauses_pauses_the_workflow(project, monkeypatch):
    """If the agent inside a step waits for an approval, so does the workflow, and
    resuming the workflow resumes the agent."""
    from keelspec.runtime import workflow as runner
    from keelspec.runtime.agent import RunResult
    from keelspec.runtime.records import RunRecord

    def record(outcome):
        return RunRecord(run_id="run-inner", agent_id="AGENT-payment-exceptions",
                         bundle_sha256="", config_sha256="", git_commit="", started_at="",
                         ended_at="", outcome=outcome, budgets_used=(), capture_content=False,
                         steps=())
    monkeypatch.setattr(runner, "run_agent",
                        lambda *a, **k: RunResult(record("awaiting_approval"), ""))
    monkeypatch.setattr(runner, "resume_agent",
                        lambda *a, **k: RunResult(record("completed"), "AC04: closed account"))
    bundle, prov, kw, _, _ = _setup(project, "SCN-wf-ac04-return", {"choice": "return"})
    first = run_workflow(bundle, prov, WF, {"case_id": "88121"}, **kw)
    assert first.outcome == "awaiting_approval"
    assert first.record["steps"][1]["agent_run_id"] == "run-inner"
    done = resume_workflow(bundle, prov, first.run_id, **kw)
    assert done.outcome == "completed" and done.answer == "AC04: closed account"
    assert [s["step"] for s in done.record["steps"]].count("investigate") == 1


def test_a_rejected_agent_approval_ends_the_agent_run_denied(project):
    import httpx
    from test_runtime import FakeRouter, call

    from keelspec.runtime.agent import resume_agent, run_agent
    from keelspec.runtime.router_client import RouterClient, RouterSettings

    bundle, prov, _, _, _ = _setup(project)
    fixtures = {"TOOL-case-management.propose_repair": {"ok": True}}
    router = RouterClient(RouterSettings(base_url="http://router.test/v1"), api_key="",
                          transport=httpx.MockTransport(FakeRouter(call(
                              "TOOL-case-management", "propose_repair",
                              {"case_id": "1", "field": "f", "new_value": "v",
                               "amount_minor": 5}))))
    kw = {"root": project, "router": router, "executor": FixtureExecutor(fixtures),
          "settings": RuntimeSettings(), "prices": {}, "telemetry": Telemetry(simulated=True)}
    first = run_agent(bundle, prov, "AGENT-payment-exceptions", "Case 1", **kw)
    assert first.record.outcome == "awaiting_approval"
    step = approvals.read(project, first.record.run_id)["requests"][0]["step"]
    approvals.reject(project, first.record.run_id, step, "Ada")
    done = resume_agent(bundle, prov, first.record.run_id, **kw)
    assert done.record.outcome == "denied"
    assert done.record.steps[-1].policy_reason == "rejected by Ada"


def test_cli_workflow_input_must_be_json(project, capsys):
    (project / "keelspec.runtime.yaml").write_text(
        "router:\n  base_url: http://router.test/v1\n", encoding="utf-8")
    assert main(["-C", str(project), "run", WF, "case 88121",
                 "--fixtures", "SCN-wf-repair-approved"]) == 2
    assert "JSON object" in capsys.readouterr().err


def test_cli_approvals_reject(project, capsys):
    approvals.request(project, "r1", WF, 6, WF, "approve-repair", [], ["payments-ops-lead"])
    assert main(["-C", str(project), "approvals", "reject", "r1", "6", "--by", "Ada"]) == 0
    assert "rejected" in capsys.readouterr().out
    assert main(["-C", str(project), "approvals", "reject", "r1"]) == 2


def test_cli_run_approve_resume(project, capsys, monkeypatch):
    from keelspec.runtime import router_client

    bundle, _, _, _, _ = _setup(project)
    monkeypatch.setattr(router_client, "RouterClient", lambda settings: Router(bundle, REPAIR))
    (project / "keelspec.runtime.yaml").write_text(
        "router:\n  base_url: http://router.test/v1\n", encoding="utf-8")
    args = ["-C", str(project), "run", WF, '{"case_id": "88121"}',
            "--fixtures", "SCN-wf-repair-approved"]
    assert main(args) == 0
    err = capsys.readouterr().err
    assert "awaiting_approval" in err and "approve|reject" in err
    run_id = list_runs(project)[0]["run_id"]
    step = approvals.read(project, run_id)["requests"][0]["step"]
    assert main(["-C", str(project), "approvals", "approve", run_id, str(step), "--by", "Ada"]) == 0
    assert main(["-C", str(project), "run", "--resume", run_id,
                 "--fixtures", "SCN-wf-repair-approved"]) == 0
    err = capsys.readouterr().err
    assert "completed" in err and "apply-repair -> done" in err
