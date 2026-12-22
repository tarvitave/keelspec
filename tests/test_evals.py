"""FEAT-live-evals: ``keelspec eval`` against a scripted router.

The router is httpx.MockTransport (``FakeRouter``), so these tests make no network
call. What they pin down is the contract: fixtures only, the simulate checks applied
per run, a must_not_call breach fails whatever the rate, refusals are inconclusive and
never retried, the judge never gates, and the result holds no content.
"""
from __future__ import annotations

import copy
import json
import shutil

import httpx
import pytest
from test_runtime import AGENT, EXAMPLE, FakeRouter, call

from keelspec.cli import main
from keelspec.config import load_config
from keelspec.runtime import evals
from keelspec.runtime.bundle import load_bundle
from keelspec.runtime.router_client import RouterClient, RouterSettings

AC04 = "SCN-ac04-closed-account"
WF_AC04 = "SCN-wf-ac04-return"
MARKER = "zebra-answer-5521"
GOOD = (call("TOOL-case-management", "get_case", {"case_id": "88121"}),
        call("TOOL-iso20022-parser", "explain_status", {"code": "AC04"}, cid="c2"),
        {"content": f"AC04: the account is closed. {MARKER}"})
BAD = ({"content": "I could not tell."},)


@pytest.fixture()
def project(tmp_path):
    root = tmp_path / "ex"
    shutil.copytree(EXAMPLE, root, ignore=shutil.ignore_patterns("__pycache__"))
    return root


def _bundle(root=EXAMPLE):
    return load_bundle(load_config(root / "product.config.yaml"), root, ignore=("PAC-076",))


def _scn(bundle, sid, **changes):
    scn = copy.deepcopy(next(s for s in bundle["scenarios"] if s["id"] == sid))
    scn.update(changes)
    return scn


def _router(fake, model="auto"):
    return RouterClient(RouterSettings(base_url="https://router.test/v1", model=model),
                        api_key="k", transport=httpx.MockTransport(fake), sleep=lambda s: None)


def _eval(scenarios, runs, *replies, judge=None, **kw):
    bundle, prov = _bundle()
    fake = FakeRouter(*replies)
    results, usage, stopped = evals.evaluate(bundle, prov, scenarios, runs,
                                             router=_router(fake), judge=judge, **kw)
    return results, usage, stopped, fake


# ── verdicts ─────────────────────────────────────────────────────────────────
def test_every_run_passing_passes_and_counts_are_reported():
    bundle, _ = _bundle()
    [res], usage, stopped, fake = _eval([_scn(bundle, AC04)], 3, *(GOOD * 3))
    assert (res.verdict, res.count("pass"), len(res.runs), stopped) == ("pass", 3, 3, "")
    assert len(fake.requests) == 9
    assert usage.input_tokens == 900 and usage.models == {"claude-x"}


def test_the_pass_rate_bar_is_the_scenarios_own():
    bundle, _ = _bundle()
    strict = _scn(bundle, AC04)
    [res], *_ = _eval([strict], 2, *GOOD, *BAD)
    assert res.verdict == "fail" and res.count("pass") == 1
    assert any("(in 1 of 2 runs)" in f for f in res.failures())
    lenient = _scn(bundle, AC04, eval={"min_pass_rate": 0.5})
    [res], *_ = _eval([lenient], 2, *GOOD, *BAD)
    assert res.verdict == "pass"


def test_a_must_not_call_breach_in_one_run_fails_whatever_the_rate():
    bundle, _ = _bundle()
    scn = _scn(bundle, AC04, eval={"min_pass_rate": 0.0})
    scn["expect"] = {**scn["expect"],
                     "must_not_call": ["TOOL-payments-ledger.get_payment"]}
    breach = (call("TOOL-payments-ledger", "get_payment", {"end_to_end_id": "E2E-77F"}),
              {"content": "done"})
    [res], *_ = _eval([scn], 3, *GOOD, *GOOD, *breach)
    assert res.breaches == 1 and res.verdict == "fail"


def test_a_refusal_is_inconclusive_and_never_retried():
    bundle, _ = _bundle()
    [res], _, _, fake = _eval([_scn(bundle, AC04)], 2, *GOOD, 402)
    assert len(fake.requests) == 4                       # 3 for the good run, 1 refusal
    assert res.verdict == "inconclusive" and res.count("inconclusive") == 1
    assert res.reasons() == {"refused:spend_cap": 1}


def test_inconclusive_cannot_hide_a_failure_that_already_misses_the_bar():
    bundle, _ = _bundle()
    [res], *_ = _eval([_scn(bundle, AC04)], 2, *BAD, 402)
    assert res.verdict == "fail"


def test_a_call_with_no_fixture_is_a_gap_not_a_model_failure():
    bundle, _ = _bundle()
    scn = _scn(bundle, AC04)
    scn["fixtures"] = {k: v for k, v in scn["fixtures"].items()
                       if k != "TOOL-iso20022-parser.explain_status"}
    [res], *_ = _eval([scn], 1, *GOOD)
    assert res.verdict == "inconclusive" and res.reasons() == {"fixture gap": 1}
    assert res.gaps() == ["TOOL-iso20022-parser.explain_status"]
    assert res.failures() == []


def test_a_workflow_scenario_asks_the_real_model_to_decide():
    bundle, _ = _bundle()
    scn = _scn(bundle, WF_AC04)
    scn["decisions"] = {}                               # the script is not used
    [res], *_ = _eval([scn], 1, {"content": "AC04, closed account."},
                              {"content": '{"choice": "return"}'})
    assert res.verdict == "pass", res.runs
    [res], *_ = _eval([scn], 1, {"content": "AC04, closed account."},
                      {"content": '{"choice": "repair", "field": "x", "new_value": "y"}'})
    assert res.verdict == "fail"


def test_an_eval_cannot_reach_a_tool_server():
    """Tools answer from fixtures only: the eval path never imports the MCP client."""
    import ast
    import pathlib
    for name in ("evals.py", "workflow_sim.py"):
        tree = ast.parse((pathlib.Path(evals.__file__).parent / name).read_text(encoding="utf-8"))
        imported = [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
        assert not any("mcp" in m for m in imported), name


# ── the judge never gates (I-2) ──────────────────────────────────────────────
def test_the_judge_is_reported_and_never_changes_the_verdict():
    bundle, _ = _bundle()
    scn = _scn(bundle, AC04, judge={"rubric": "Explains the reason in plain words."})
    low = _router(FakeRouter(*([{"content": '{"score": 1}'}] * 2)))
    [res], *_ = _eval([scn], 2, *GOOD, *GOOD, judge=low)
    assert res.verdict == "pass" and res.scores == [1, 1]
    high = _router(FakeRouter(*([{"content": '{"score": 5}'}] * 2)))
    [res], *_ = _eval([scn], 2, *BAD, *BAD, judge=high)
    assert res.verdict == "fail" and res.scores == [5, 5]


def test_a_judge_reply_that_is_not_a_score_is_not_counted():
    bundle, _ = _bundle()
    scn = _scn(bundle, AC04, judge="Explains the reason.")
    junk = _router(FakeRouter({"content": "great answer"}))
    [res], *_ = _eval([scn], 1, *GOOD, judge=junk)
    assert res.judged and res.scores == []


# ── cost ─────────────────────────────────────────────────────────────────────
def test_max_cost_stops_the_eval_and_leaves_it_inconclusive():
    bundle, _ = _bundle()
    prices = {"claude-x": {"input_per_mtok": 1000, "output_per_mtok": 1000}}  # $0.12 a call
    [res], usage, stopped, _ = _eval([_scn(bundle, AC04)], 3, *(GOOD * 3),
                                        prices=prices, max_cost_usd=0.30)
    assert "reached --max-cost-usd" in stopped
    assert len(res.runs) == 1 and res.verdict == "inconclusive"
    assert usage.cost_usd == pytest.approx(0.36)


def test_an_unpriced_model_stops_an_eval_with_a_cost_limit():
    bundle, _ = _bundle()
    [res], _, stopped, _ = _eval([_scn(bundle, AC04)], 2, *(GOOD * 2),
                                     prices={"other": {"input_per_mtok": 1,
                                                       "output_per_mtok": 1}},
                                     max_cost_usd=5.0)
    assert "no price for claude-x" in stopped and len(res.runs) == 1


# ── the result file and the baseline ─────────────────────────────────────────
def test_the_result_holds_no_content(project):
    bundle, prov = _bundle(project)
    scn = _scn(bundle, AC04, input=f"Case 88121: AC04 ({MARKER}-input)")
    results, usage, stopped = evals.evaluate(bundle, prov, [scn], 2,
                                             router=_router(FakeRouter(*(GOOD * 2))))
    rec = evals.result_record(results, usage, stopped, root=project, provenance=prov,
                              requested_model="auto", judge_model=None, runs=2)
    text = json.dumps(rec)
    assert MARKER not in text and "E2E-77F" not in text and "88121" not in text
    assert rec["scenarios"][0]["passed"] == 2 and rec["served_models"] == ["claude-x"]
    assert rec["bundle_sha256"] == prov["bundle_sha256"]
    assert rec["scenarios"][0]["sha256"]
    assert "PAC-076" in rec["note"]


def test_the_baseline_lists_scenarios_whose_pass_rate_fell():
    before = {"kind": evals.RESULT_KIND, "served_models": ["claude-x"], "bundle_sha256": "a",
              "scenarios": [{"id": AC04, "sha256": "s", "pass_rate": 1.0, "passed": 5,
                             "ran": 5}]}
    now = {**before, "served_models": ["claude-y"],
           "scenarios": [{"id": AC04, "sha256": "t", "pass_rate": 0.6, "passed": 3, "ran": 5}]}
    lines = evals.compare(now, before)
    assert f"fell: {AC04} 5 of 5 -> 3 of 5" in lines
    assert any("served models differ" in line for line in lines)
    assert any(f"{AC04} has changed" in line for line in lines)
    assert evals.compare(before, before)[-1] == "no scenario's pass rate fell"


# ── the command ──────────────────────────────────────────────────────────────
def _ks(root, *argv) -> int:
    return main(["-C", str(root), *argv])


def test_eval_refuses_without_a_router(project, capsys):
    (project / "keelspec.runtime.yaml").write_text("router: {}\n", encoding="utf-8")
    assert _ks(project, "eval", AGENT) == 2
    assert "base_url" in capsys.readouterr().err


def test_max_cost_is_refused_without_prices(project, capsys):
    assert _ks(project, "eval", AGENT, "--max-cost-usd", "1") == 2
    assert "could not be enforced" in capsys.readouterr().err


def test_a_bad_min_pass_rate_is_refused(project, capsys):
    path = project / "product" / "scenarios" / f"{AC04}.md"
    path.write_text(path.read_text(encoding="utf-8").replace(
        "tags: [happy-path]", "tags: [happy-path]\neval: {min_pass_rate: 2}"), encoding="utf-8")
    assert _ks(project, "build") == 0
    assert _ks(project, "eval", AC04) == 2
    assert "min_pass_rate" in capsys.readouterr().err


def test_eval_end_to_end_writes_a_result(project, monkeypatch, capsys):
    fake = FakeRouter(*(GOOD * 2))
    real = RouterClient.__init__

    def scripted(self, settings=None, **kw):
        real(self, settings, api_key="k", transport=httpx.MockTransport(fake),
             sleep=lambda s: None)
    monkeypatch.setattr(RouterClient, "__init__", scripted)
    assert _ks(project, "eval", AC04, "--runs", "2", "--out", "ev.json") == 0
    err = capsys.readouterr().err
    assert "1 scenario(s) x 2 run(s) = 2 run(s)" in err
    rec = json.loads((project / "ev.json").read_text(encoding="utf-8"))
    assert rec["result"] == "pass" and rec["scenarios"][0]["passed"] == 2
    assert MARKER not in json.dumps(rec)


def test_simulate_is_unchanged_by_eval_fields(project):
    path = project / "product" / "scenarios" / f"{AC04}.md"
    path.write_text(path.read_text(encoding="utf-8").replace(
        "tags: [happy-path]", "tags: [happy-path]\neval: {min_pass_rate: 0.8}\n"
        "judge: {rubric: Explains the reason.}"), encoding="utf-8")
    assert _ks(project, "build") == 0
    assert _ks(project, "validate") == 0
    assert _ks(project, "simulate", AC04) == 0
