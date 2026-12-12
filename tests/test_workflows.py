"""Governed workflows: the WF- type, PAC-080..089, workflow simulation, the agent
inventory, the read-only runs / approvals / evidence tools, and the code-block policy.

The example's WF-payment-exception is the fixture: it validates clean, every one of
its branches is taken by a scenario, and a copy broken in one place raises exactly
the code for that place.
"""
from __future__ import annotations

import json
import pathlib
import shutil

import pytest
import yaml

from keelspec import inventory, mcp, workflows
from keelspec.cli import main
from keelspec.config import Config, load_config
from keelspec.diagnostics import CODES, block_of
from keelspec.engine import build, load, parse_frontmatter, validate
from keelspec.index import ProductIndex
from keelspec.runtime import approvals, records
from keelspec.runtime.bundle import load_bundle
from keelspec.runtime.simulate import run_scenario, select, simulate
from keelspec.runtime.workflow_sim import Stop, resolve, walk

EXAMPLE = pathlib.Path(__file__).resolve().parent.parent / "examples" / "payments-exceptions"
WF = "workflows/WF-payment-exception.md"
WF_ID = "WF-payment-exception"


@pytest.fixture()
def example(tmp_path) -> pathlib.Path:
    root = tmp_path / "ex"
    shutil.copytree(EXAMPLE, root, ignore=shutil.ignore_patterns("__pycache__", ".keelspec"))
    return root


def _check(root: pathlib.Path):
    cfg = load_config(root / "product.config.yaml")
    build(cfg, root)
    return validate(cfg, root)


def _codes(report) -> list[str]:
    return sorted(d.code for d in report.diagnostics)


def _rewrite(root: pathlib.Path, rel: str, change) -> None:
    path = root / "product" / rel
    meta, body = parse_frontmatter(path)
    change(meta)
    path.write_text("---\n" + yaml.safe_dump(meta, sort_keys=False) + "---\n" + body + "\n",
                    encoding="utf-8")


def _step(meta: dict, sid: str) -> dict:
    return next(s for s in meta["steps"] if s["id"] == sid)


def _findings(report, code: str) -> list[str]:
    return [d.message for d in report.diagnostics if d.code == code]


# ── the preset ───────────────────────────────────────────────────────────────
def test_workflows_preset_adds_the_type_and_widens_scenarios():
    cfg = Config.model_validate({"presets": ["agents", "workflows"], "types": []})
    assert [t.name for t in cfg.types][-1] == "workflows"
    scn = cfg.type_by_name("scenarios")
    assert "agent" not in scn.required and "workflow" in scn.fields
    assert any(r.field == "workflow" for r in scn.references)
    assert workflows.enabled(cfg)


def test_workflows_preset_needs_agents():
    with pytest.raises(ValueError, match="needs"):
        Config.model_validate({"presets": ["workflows"], "types": []})


def test_agents_alone_is_unchanged():
    cfg = Config.model_validate({"presets": ["agents"], "types": []})
    assert "agent" in cfg.type_by_name("scenarios").required
    assert not workflows.enabled(cfg)


def test_codes_080_to_089_are_registered_and_owned_by_the_core():
    for n in range(80, 90):
        assert f"PAC-0{n}" in CODES
    assert block_of("PAC-083") == "keelspec (core library)"
    assert block_of("PAC-901").startswith("your project")
    assert block_of("PAC-150").startswith("unassigned official-pack")
    assert block_of("nope") == "not a PAC-NNN code"
    assert block_of("PAC-1000") == "outside PAC-000..PAC-999"


# ── the example ──────────────────────────────────────────────────────────────
def test_the_example_workflow_validates_clean_and_covers_every_branch():
    cfg = load_config(EXAMPLE / "product.config.yaml")
    assert validate(cfg, EXAMPLE).diagnostics == []
    wf = next(w for w in load(cfg, EXAMPLE)["workflows"] if w["id"] == WF_ID)
    assert len(workflows.branches(wf)) == 8


# ── one break, one code ──────────────────────────────────────────────────────
def test_pac080_unreachable_step(example):
    _rewrite(example, WF, lambda m: m["steps"].append(
        {"id": "orphan", "kind": "handoff", "to": "nobody"}))
    assert _findings(_check(example), "PAC-080") == [
        f"{WF_ID}: step 'orphan' cannot be reached from 'open-case'"]


def test_pac081_unbounded_loop_and_a_bound_fixes_it(example):
    def loop(m):
        _step(m, "approve-repair")["rejected"] = "investigate"
    _rewrite(example, WF, loop)
    assert "PAC-081" in _codes(_check(example))

    _rewrite(example, WF, lambda m: _step(m, "investigate").update(max_visits=2))
    assert "PAC-081" not in _codes(_check(example))


def test_pac082_route_to_nowhere_and_unrouted_choice(example):
    def broken(m):
        _step(m, "classify")["choices"]["return"] = "send-back"
        _step(m, "classify")["choices"]["hold"] = None
    _rewrite(example, WF, broken)
    found = _findings(_check(example), "PAC-082")
    assert any("'send-back', which is not a step" in f for f in found)
    assert any("choice 'hold' routes nowhere" in f for f in found)


def test_pac082_start_that_is_not_a_step(example):
    _rewrite(example, WF, lambda m: m.update(start="begin"))
    assert "PAC-082" in _codes(_check(example))


def test_pac083_a_repair_routed_around_the_approval(example):
    """The demo: send `repair` straight to the money step."""
    _rewrite(example, WF, lambda m: _step(m, "classify")["choices"].update(repair="apply-repair"))
    found = _findings(_check(example), "PAC-083")
    assert len(found) == 1
    assert "calls TOOL-case-management.propose_repair" in found[0]
    assert "open-case -> investigate -> classify -> apply-repair" in found[0]


def test_pac083_a_rejection_is_not_an_approval(example):
    _rewrite(example, WF, lambda m: _step(m, "approve-repair").update(rejected="apply-repair"))
    assert "PAC-083" in _codes(_check(example))


def test_pac083_an_agent_step_that_can_move_money_unattended(example):
    _rewrite(example, "policies/POL-repair-needs-approval.md",
             lambda m: m.update(effect="allow"))
    found = _findings(_check(example), "PAC-083")
    assert any("runs AGENT-payment-exceptions, which may call "
               "TOOL-case-management.propose_repair unattended" in f for f in found)


def test_pac084_human_step_without_timeout_or_escalation(example):
    _rewrite(example, WF, lambda m: _step(m, "approve-repair").pop("timeout"))
    assert any("has no timeout" in f for f in _findings(_check(example), "PAC-084"))

    _rewrite(example, WF, lambda m: _step(m, "approve-repair").update(timeout={"hours": 0}))
    found = _findings(_check(example), "PAC-084")
    assert any("needs minutes, hours or days" in f for f in found)
    assert any("no step to escalate to" in f for f in found)


def test_pac085_reads_that_do_not_hold(example):
    def broken(m):
        _step(m, "open-case")["args"] = {"case_id": "{input.case_number}"}
        _step(m, "note-return")["args"]["text"] = "{lookup.amount_minor}"   # not on this path
        _step(m, "apply-repair")["args"]["field"] = "{classify.colour}"     # not an output
        _step(m, "investigate")["input"] = "{nowhere.x}"
    _rewrite(example, WF, broken)
    found = _findings(_check(example), "PAC-085")
    assert any("input.case_number, which is not one of the inputs" in f for f in found)
    assert any("'lookup' does not run before it on every path" in f for f in found)
    assert any("classify.colour, but 'classify' produces" in f for f in found)
    assert any("'nowhere' is not a step" in f for f in found)


def test_pac085_input_without_declared_inputs(example):
    _rewrite(example, WF, lambda m: m.pop("inputs"))
    assert any("declares no inputs" in f for f in _findings(_check(example), "PAC-085"))


def test_pac086_budget_smaller_than_the_cheapest_route(example):
    _rewrite(example, WF, lambda m: m.update(budgets={"max_steps": 5, "max_cost_usd": 0.1}))
    report = _check(example)
    found = [d for d in report.diagnostics if d.code == "PAC-086"]
    assert len(found) == 2 and all(d.severity == "warning" for d in found)
    assert report.ok


def test_pac087_untested_branch_is_a_warning(example):
    (example / "product/scenarios/SCN-wf-approval-times-out.md").unlink()
    _rewrite(example, WF, lambda m: m["scenarios"].remove("SCN-wf-approval-times-out"))
    report = _check(example)
    assert _findings(report, "PAC-087") == [
        f"{WF_ID}: no scenario's expect.path takes approve-repair:timeout"]
    assert report.ok


def test_pac088_malformed_steps(example):
    def broken(m):
        m["steps"].append({"id": "open-case", "kind": "end"})
        m["steps"].append({"id": "fan", "kind": "parallel"})
        m["steps"].append({"kind": "end"})
        m["steps"].append({"id": "input", "kind": "end"})
        _step(m, "size")["rule"] = {"arg": "lookup.amount_minor", "op": "~", "value": 1}
        _step(m, "lookup").pop("next")
        _step(m, "investigate")["max_visits"] = 0
    _rewrite(example, WF, broken)
    found = _findings(_check(example), "PAC-088")
    assert any("'open-case' is used twice" in f for f in found)
    assert any("'parallel'" in f and "not a step kind yet" in f for f in found)
    assert any("steps[" in f and "has no id" in f for f in found)
    assert any("'input' is reserved" in f for f in found)
    assert any("step 'size' rule: rule.op" in f for f in found)
    assert any("step 'lookup' (tool) needs 'next'" in f for f in found)
    assert any("max_visits must be" in f for f in found)


def test_unresolved_agent_tool_and_operation_are_pac020(example):
    def broken(m):
        _step(m, "investigate")["agent"] = "AGENT-nobody"
        _step(m, "lookup")["tool"] = "TOOL-nothing"
        _step(m, "note-return")["operation"] = "shred_case"
    _rewrite(example, WF, broken)
    found = _findings(_check(example), "PAC-020")
    assert any("AGENT-nobody" in f for f in found)
    assert any("TOOL-nothing" in f for f in found)
    assert any("'shred_case' is not declared" in f for f in found)


def test_pac089_scenarios_that_do_not_fit(example):
    rel = "scenarios/SCN-wf-repair-approved.md"

    def broken(m):
        m["input"] = {"case": "88121"}
        m["decisions"] = {"classify": "refund", "size": "then"}
        m["approvals"] = {"approve-repair": "maybe", "lookup": "approved"}
        m["fixtures"]["TOOL-case-management.delete_case"] = {}
        m["expect"]["path"] = ["investigate"]
    _rewrite(example, rel, broken)
    found = _findings(_check(example), "PAC-089")
    assert any("input has no 'case_id'" in f for f in found)
    assert any("decisions.classify is 'refund'" in f for f in found)
    assert any("'size', which is not a decision step" in f for f in found)
    assert any("approvals.approve-repair is 'maybe'" in f for f in found)
    assert any("'lookup', which is not a human step" in f for f in found)
    assert any("delete_case, which no step" in f for f in found)
    assert any("starts at 'investigate'" in f for f in found)


@pytest.mark.parametrize("path, message", [
    (["open-case", "nowhere"], "is not a step"),
    (["open-case", "investigate", "classify"], "needs one of"),
    (["open-case:x"], "does not branch"),
    (["open-case", "classify:repair"], "is not a route"),
])
def test_pac089_expected_paths_are_checked_statically(example, path, message):
    _rewrite(example, "scenarios/SCN-wf-ac04-return.md",
             lambda m: m["expect"].update(path=path))
    assert any(message in f for f in _findings(_check(example), "PAC-089"))


def test_pac089_scenario_with_both_or_neither(example):
    _rewrite(example, "scenarios/SCN-wf-ac04-return.md",
             lambda m: m.update(agent="AGENT-payment-exceptions"))
    assert any("names both" in f for f in _findings(_check(example), "PAC-089"))
    _rewrite(example, "scenarios/SCN-wf-ac04-return.md",
             lambda m: (m.pop("agent"), m.pop("workflow")))
    assert any("'agent' or 'workflow'" in f for f in _findings(_check(example), "PAC-001"))


def test_pac089_listed_scenario_for_another_workflow(example):
    _rewrite(example, WF, lambda m: m["scenarios"].append("SCN-ac04-closed-account"))
    assert any("does not name workflow" in f for f in _findings(_check(example), "PAC-089"))


def test_steps_must_be_a_list(example):
    _rewrite(example, WF, lambda m: m.update(steps={"a": 1}))
    assert "PAC-088" in _codes(_check(example))


# ── simulation ───────────────────────────────────────────────────────────────
def _bundle(root: pathlib.Path):
    cfg = load_config(root / "product.config.yaml")
    return load_bundle(cfg, root, ignore=("PAC-076",))


def test_every_workflow_scenario_passes_and_reports_its_path():
    bundle, prov = _bundle(EXAMPLE)
    results = simulate(bundle, prov, WF_ID)
    assert len(results) == 6 and all(r.passed for r in results), [r.failures for r in results]
    approved = next(r for r in results if r.scenario_id == "SCN-wf-repair-approved")
    assert approved.outcome == "completed"
    assert "approve-repair:approved -> apply-repair -> done" in approved.notes[0]


def test_select_by_workflow_and_unknown_target():
    bundle, _ = _bundle(EXAMPLE)
    assert {s["id"] for s in select(bundle, WF_ID)} == set(
        next(w for w in bundle["workflows"] if w["id"] == WF_ID)["scenarios"])
    with pytest.raises(KeyError, match="workflow"):
        select(bundle, "WF-nothing")


def _scenario(bundle: dict, sid: str) -> dict:
    return json.loads(json.dumps(next(s for s in bundle["scenarios"] if s["id"] == sid)))


def _wf(bundle: dict) -> dict:
    return json.loads(json.dumps(next(w for w in bundle["workflows"] if w["id"] == WF_ID)))


def test_a_wrong_expected_path_fails():
    bundle, prov = _bundle(EXAMPLE)
    scn = _scenario(bundle, "SCN-wf-ac04-return")
    scn["expect"]["path"] = ["open-case", "investigate", "classify:escalate", "escalate"]
    scn["expect"]["must_call"] = ["TOOL-case-management.propose_repair"]
    scn["expect"]["must_not_call"] = ["TOOL-case-management.add_comment"]
    result = run_scenario(bundle, prov, scn)
    assert not result.passed
    assert any(f.startswith("path: expected") for f in result.failures)
    assert any("must_call" in f for f in result.failures)
    assert any("must_not_call" in f for f in result.failures)


@pytest.mark.parametrize("change, outcome", [
    (lambda s: s.update(decisions={"classify": "refund"}), "stopped:classify:invalid_choice"),
    (lambda s: s.update(decisions={}), "no_decision:classify"),
    (lambda s: s.pop("approvals"), "no_approval:approve-repair"),
    (lambda s: s["fixtures"].pop("TOOL-case-management.get_case"),
     "stopped:open-case:tool_error"),
    (lambda s: s["fixtures"]["TOOL-payments-ledger.get_payment"].pop("amount_minor"),
     "stopped:size:unevaluable"),
    (lambda s: s.update(input={"case_id": None}) or s["fixtures"].update(
        {"TOOL-case-management.get_case": {"end_to_end_id": "E2E-77F"}}),
     "unresolved:open-case.case_id"),
])
def test_walks_that_stop(change, outcome):
    bundle, prov = _bundle(EXAMPLE)
    scn = _scenario(bundle, "SCN-wf-repair-approved")
    change(scn)
    assert walk(bundle, prov, _wf(bundle), scn)["outcome"] == outcome


def test_rejection_with_no_route_ends_the_walk_and_max_visits_bounds_a_loop():
    bundle, prov = _bundle(EXAMPLE)
    wf = _wf(bundle)
    human = next(s for s in wf["steps"] if s["id"] == "approve-repair")
    human.pop("rejected")
    scn = _scenario(bundle, "SCN-wf-repair-rejected")
    walked = walk(bundle, prov, wf, scn)
    assert walked["outcome"] == "rejected"
    assert walked["path"][-1] == "approve-repair:rejected"

    human["rejected"] = "investigate"
    next(s for s in wf["steps"] if s["id"] == "investigate")["max_visits"] = 2
    assert walk(bundle, prov, wf, scn)["outcome"] == "max_visits:investigate"


def test_an_agent_step_that_does_not_complete_stops_the_workflow():
    bundle, prov = _bundle(EXAMPLE)
    agent = next(a for a in bundle["agents"] if a["id"] == "AGENT-payment-exceptions")
    agent["budgets"] = {**agent["budgets"], "max_steps": 1}
    walked = walk(bundle, prov, _wf(bundle), _scenario(bundle, "SCN-wf-ac04-return"))
    assert walked["outcome"].startswith("stopped:investigate:")
    assert walked["path"] == ["open-case", "investigate"]


def test_resolve_keeps_types_and_interpolates():
    state = {"lookup": {"amount_minor": 125000, "m": {"x": "y"}}}
    assert resolve("{lookup.amount_minor}", state) == 125000
    assert resolve({"a": ["n={lookup.m.x}"]}, state) == {"a": ["n=y"]}
    assert resolve(7, state) == 7
    with pytest.raises(Stop):
        resolve("{lookup.nope}", state)


def test_simulate_cli_targets_a_workflow(example, capsys):
    assert main(["-C", str(example), "simulate", WF_ID]) == 0
    out = capsys.readouterr().out
    assert out.count("PASS") == 6 and "path: open-case" in out


def test_a_workflow_scenario_for_a_missing_workflow_cannot_run():
    bundle, prov = _bundle(EXAMPLE)
    scn = _scenario(bundle, "SCN-wf-ac04-return")
    scn["workflow"] = "WF-gone"
    result = run_scenario(bundle, prov, scn)
    assert not result.passed and "no workflow" in result.failures[0]


# ── the agent inventory ──────────────────────────────────────────────────────
def test_inventory_rows_are_derived_from_the_spec(example):
    rows = inventory.rows(load(load_config(example / "product.config.yaml"), example), example)
    row = rows[0]
    assert row["id"] == "AGENT-payment-exceptions"
    assert row["strongest_side_effect"] == "money"
    assert {m["operation"]: m["guard"] for m in row["money_operations"]} == {
        "TOOL-case-management.propose_repair": "approval",
        "TOOL-case-management.release_funds": "deny"}
    assert row["approvers"] == ["payments-ops-lead"]
    assert row["workflows"] == [WF_ID]
    assert row["simulation"] == "not simulated"


def test_inventory_follows_the_policies(example):
    _rewrite(example, "policies/POL-repair-needs-approval.md", lambda m: m.update(effect="allow"))
    (example / "product/policies/POL-no-funds-movement.md").unlink()
    _rewrite(example, "agents/AGENT-payment-exceptions.md",
             lambda m: m["policies"].remove("POL-no-funds-movement"))
    row = inventory.rows(load(load_config(example / "product.config.yaml"), example))[0]
    assert {m["operation"]: m["guard"] for m in row["money_operations"]} == {
        "TOOL-case-management.propose_repair": "unguarded",
        "TOOL-case-management.release_funds": "default-deny"}


def test_inventory_reports_simulation_evidence(example, capsys):
    assert main(["-C", str(example), "simulate", "--evidence"]) == 0
    capsys.readouterr()
    rows = inventory.rows(load(load_config(example / "product.config.yaml"), example), example)
    assert rows[0]["simulation"] == "3/3 passed"
    (example / "product/scenarios/SCN-ac04-closed-account.md").write_text(
        (example / "product/scenarios/SCN-ac04-closed-account.md").read_text(encoding="utf-8")
        + "\n", encoding="utf-8")
    rows = inventory.rows(load(load_config(example / "product.config.yaml"), example), example)
    assert rows[0]["simulation"] == "2/3 passed, 1 changed since"


def test_inventory_formats_and_cli(example, capsys):
    rows = inventory.rows(load(load_config(example / "product.config.yaml"), example))
    assert inventory.render(rows, "csv").splitlines()[0].startswith("id,title,owner")
    assert json.loads(inventory.render(rows, "json"))["schema"] == "keelspec-agent-inventory/1"
    assert "No agents." in inventory.render([], "md")
    assert main(["-C", str(example), "inventory", "--format", "csv", "-o", "inv.csv"]) == 0
    assert (example / "inv.csv").read_text(encoding="utf-8").startswith("id,")
    assert main(["-C", str(example), "inventory"]) == 0
    assert "| AGENT-payment-exceptions | payments-ops | high |" in capsys.readouterr().out


def test_inventory_needs_the_agents_preset(capsys):
    quick = EXAMPLE.parent / "quickstart"
    assert main(["-C", str(quick), "inventory"]) == 2
    assert "presets: [agents]" in capsys.readouterr().err


# ── read-only MCP tools ──────────────────────────────────────────────────────
def test_mcp_agent_inventory_matches_the_cli():
    idx = ProductIndex.build(load_config(EXAMPLE / "product.config.yaml"), EXAMPLE)
    out = mcp.agent_inventory(idx)
    assert out["schema"] == "keelspec-agent-inventory/1"
    assert out["agents"][0]["id"] == "AGENT-payment-exceptions"


def test_mcp_runs_and_approvals(example):
    from keelspec.runtime.agent import run_agent
    from keelspec.runtime.fixtures import FixtureExecutor
    from keelspec.runtime.router_client import RuntimeSettings
    from keelspec.runtime.simulate import ScriptedModel
    from keelspec.runtime.telemetry import Telemetry

    bundle, prov = _bundle(example)
    scn = next(s for s in bundle["scenarios"] if s["id"] == "SCN-ac04-closed-account")
    run_agent(bundle, prov, "AGENT-payment-exceptions", scn["input"], root=example,
              router=ScriptedModel(bundle, "AGENT-payment-exceptions"),
              executor=FixtureExecutor(scn["fixtures"]), settings=RuntimeSettings(),
              prices={}, telemetry=Telemetry(simulated=True))
    runs = mcp.runs_list(example)
    assert len(runs) == 1 and runs[0]["outcome"] == "completed"
    assert mcp.runs_list(example, agent_id="AGENT-other") == []
    assert mcp.runs_list(example, outcome="denied") == []
    full = mcp.run_get(example, runs[0]["run_id"])
    assert full["agent_id"] == "AGENT-payment-exceptions" and full["steps"]
    assert "error" in mcp.run_get(example, "../etc")
    assert "error" in mcp.run_get(example, "no-such-run")

    approvals.request(example, "r1", "AGENT-payment-exceptions", 3, "TOOL-case-management",
                      "propose_repair", ["POL-repair-needs-approval"], ["payments-ops-lead"])
    approvals.request(example, "r2", "AGENT-payment-exceptions", 4, "TOOL-case-management",
                      "propose_repair", ["POL-repair-needs-approval"], ["payments-ops-lead"])
    approvals.approve(example, "r2", 4, "Ada")
    pending = mcp.approvals_pending(example)
    assert [(p["run_id"], p["step"]) for p in pending] == [("r1", 3)]
    assert not hasattr(mcp, "approve")


def test_mcp_evidence_list_and_verify(example, capsys):
    assert main(["-C", str(example), "simulate", "--evidence", ".keelspec/evidence/sim.json"]) == 0
    capsys.readouterr()
    (example / ".keelspec/evidence/junk.json").write_text("{", encoding="utf-8")
    listed = {e["file"]: e for e in mcp.evidence_list(example)}
    assert listed["sim.json"]["simulation"] == {"passed": 9, "scenarios": 9}
    assert listed["junk.json"]["error"]
    verified = mcp.evidence_verify(example, "sim.json")
    assert verified["file"] == "sim.json" and isinstance(verified["problems"], list)
    assert "error" in mcp.evidence_verify(example, "../../product.config.yaml")
    assert "error" in mcp.evidence_verify(example, "junk.json")
    assert "error" in mcp.evidence_verify(example, "absent.json")
    assert records.list_runs(example) == []
