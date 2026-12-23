"""FEAT-external-gate-evidence: a risk tier requires results from the team's own tools.

Units for the SARIF rules, the binding and the refusals, then the line and
merge-check end to end with the same fake builder and stub critics as
test_factory.py. Nothing here calls a model or a real scanner.
"""
# ruff: noqa: F811  (the shared fixtures from test_factory are parameters here)
from __future__ import annotations

import json
import subprocess

from test_factory import CLEAN_OK, CONFIG, _git, _orchestrate, agent, line_env, repo  # noqa: F401

from keelspec import gate_evidence as G
from keelspec.config import Delivery, EvidenceSource, RiskTier

SCAN = """\
import json, subprocess, sys
path, level = sys.argv[1], sys.argv[2]
head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
results = [] if level == "clean" else [{"ruleId": "py.eval", "level": level,
    "message": {"text": "SECRET-FINDING-TEXT"},
    "locations": [{"physicalLocation": {"artifactLocation": {"uri": "src/app.py"}}}]}]
json.dump({"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "fake"}},
    "versionControlProvenance": [{"repositoryUri": "x", "revisionId": head}],
    "results": results}]}, open(path, "w"))
"""
EDIT = {"write": {"src/app.py": "def total(xs):\n    return sum(xs or [])\n"}}


def _src(**kw) -> EvidenceSource:
    return EvidenceSource(**{"id": "scan", "kind": "sarif", "path": "out.sarif", **kw})


def _sarif(*results, rules=None, head=None) -> dict:
    run: dict = {"tool": {"driver": {"name": "t", "rules": rules or []}},
                 "results": list(results)}
    if head:
        run["versionControlProvenance"] = [{"revisionId": head}]
    return {"version": "2.1.0", "runs": [run]}


def _r(rule="r1", level="error", **kw) -> dict:
    return {"ruleId": rule, "level": level, "message": {"text": "do not record me"}, **kw}


# ── configuration (PAC-090, PAC-091) ─────────────────────────────────────────
def test_config_problems_name_each_mistake():
    d = Delivery(
        evidence=[EvidenceSource(id="a", kind="sarif"),
                  EvidenceSource(id="a", kind="command"),
                  EvidenceSource(id="b", kind="zap"),
                  EvidenceSource(id="c", kind="sarif", path="x", fail_on="high",
                                 max_results={"warning": -1, "critical": 2},
                                 ignore_rules={"r": "", "s": "accepted: test code only"})],
        tiers=[RiskTier(name="high", require_evidence=["a", "nope"])])
    found = G.config_problems(d)
    codes = [c for c, _, _ in found]
    text = " | ".join(m for _, m, _ in found)
    assert codes.count("PAC-090") == 1 and "'nope'" in text
    for bit in ("declared twice", "has no path", "has no command", "kind 'zap'",
                "fail_on 'high'", "warning: -1", "critical: 2", "waives rule 'r'"):
        assert bit in text, bit
    assert "waives rule 's'" not in text
    assert G.config_problems(Delivery()) == [] and G.config_problems(None) == []


def test_validate_reports_the_codes(repo, capsys):
    from keelspec.cli import main
    cfg = repo / "product.config.yaml"
    cfg.write_text(cfg.read_text().replace("      ai_approval: true\n",
                                           "      ai_approval: true\n"
                                           "      require_evidence: [missing]\n"))
    capsys.readouterr()
    assert main(["-C", str(repo), "validate"]) == 1
    out = capsys.readouterr()
    assert "PAC-090" in out.out + out.err and "product.config.yaml" in out.out + out.err


# ── the SARIF rules ──────────────────────────────────────────────────────────
def test_levels_defaults_and_non_failures():
    rules = [{"id": "r2", "defaultConfiguration": {"level": "error"}}]
    data = _sarif(_r("r1", "warning"), {"ruleId": "r2", "ruleIndex": 0},
                  {"ruleId": "r3"},                       # SARIF's default: warning
                  _r("r4", "error", kind="pass"),          # not a failure
                  _r("r5", "none"), rules=rules)
    res = G.read_sarif(data, _src(fail_on="none"))
    assert res.counts == {"error": 1, "warning": 2, "note": 0} and res.result == "pass"
    assert G.read_sarif(data, _src()).result == "fail"
    assert G.read_sarif(_sarif(_r(level="warning")), _src()).result == "pass"
    assert G.read_sarif(_sarif(_r(level="warning")), _src(fail_on="warning")).result == "fail"


def test_count_limits():
    data = _sarif(*[_r(f"w{i}", "warning") for i in range(6)])
    assert G.read_sarif(data, _src(max_results={"warning": 6})).result == "pass"
    res = G.read_sarif(data, _src(max_results={"warning": 5}))
    assert res.result == "fail" and "6 warning over the limit of 5" in res.reason


def test_waivers_need_the_teams_reason_and_in_sarif_suppressions_do_not_count():
    data = _sarif(_r("py.eval"), _r("py.eval"),
                  _r("py.exec", suppressions=[{"kind": "inSource"}]))
    res = G.read_sarif(data, _src(ignore_rules={"py.eval": "fixture code, never shipped"}))
    assert res.result == "fail" and res.counts["error"] == 1     # the suppression ignored
    assert res.waived == [{"rule": "py.eval", "reason": "fixture code, never shipped",
                           "results": 2}]


def test_missing_and_unbound_evidence_fails():
    assert G.read_sarif({"runs": []}, _src()).result == "fail"
    assert G.read_sarif("nonsense", _src()).result == "fail"
    res = G.read_sarif(_sarif(head="abc"), _src(), head="def")
    assert res.result == "fail" and res.reason.startswith("unbound")
    ok = G.read_sarif(_sarif(head="def"), _src(), head="def")
    assert ok.result == "pass" and ok.bound == {"commit": "def"}


def test_the_record_holds_no_tool_content():
    res = G.read_sarif(_sarif(_r(locations=[{"physicalLocation": {
        "artifactLocation": {"uri": "src/secret_place.py"}}}])), _src())
    text = json.dumps(res.to_dict())
    assert "do not record me" not in text and "secret_place" not in text
    assert res.rules == {"r1": 1}


# ── binding and refusals ─────────────────────────────────────────────────────
def test_the_tree_hash_sees_the_change_and_leaves_the_index_alone(repo):
    before = G.tree_hash(repo)
    status = _git(repo, "status", "--porcelain")
    (repo / "src" / "new.py").write_text("X = 1\n")
    after = G.tree_hash(repo)
    assert before and after and before != after
    assert _git(repo, "status", "--porcelain") == status + "?? src/new.py\n"


def test_a_sarif_file_the_change_left_is_refused_and_ours_is_deleted(repo):
    (repo / "scan.py").write_text(SCAN)
    src = _src(command="python scan.py out.sarif clean")
    (repo / "out.sarif").write_text("{}")
    [res] = G.evaluate([src], repo, mode="line")
    assert res.result == "fail" and "existed before the scanner ran" in res.reason
    (repo / "out.sarif").unlink()
    [res] = G.evaluate([src], repo, mode="line")
    assert res.result == "pass" and res.bound.get("tree")
    assert not (repo / "out.sarif").exists()
    [res] = G.evaluate([_src(path="product/x.sarif", command="python scan.py x clean")],
                       repo, mode="line")
    assert res.result == "fail" and "inside product/" in res.reason


def test_in_ci_a_committed_sarif_file_is_refused(repo):
    (repo / "out.sarif").write_text(json.dumps(_sarif()))
    _git(repo, "add", "out.sarif")
    _git(repo, "commit", "-qm", "sneaky")
    [res] = G.evaluate([_src()], repo, mode="ci")
    assert res.result == "fail" and "committed in git" in res.reason


def test_a_sarif_source_without_a_command_waits_for_ci_in_the_line(repo):
    [res] = G.evaluate([_src()], repo, mode="line")
    assert res.result == "pending"
    [res] = G.evaluate([_src()], repo, mode="ci")
    assert res.result == "fail" and "no file" in res.reason


# ── the line and merge-check ─────────────────────────────────────────────────
def _require(repo, sources: str, ids: str) -> None:
    cfg = repo / "product.config.yaml"
    text = cfg.read_text().replace("      ai_approval: true\n",
                                   f"      ai_approval: true\n      require_evidence: [{ids}]\n")
    cfg.write_text(text + "  evidence:\n" + sources)
    (repo / "scan.py").write_text(SCAN)
    (repo / ".gitignore").write_text("results/\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "evidence")


def test_failing_evidence_refutes_and_blocks_the_gate(repo, agent, line_env, capsys):
    _require(repo, "    - id: lint\n      kind: command\n"
                   "      command: python -c \"import sys; sys.exit(4)\"\n", "lint")
    line_env(agent(EDIT, CLEAN_OK, EDIT, EDIT, EDIT))
    code, report, err = _orchestrate(repo, capsys, "--max-repair", "1")
    assert code == 1 and report["status"] != "proposed"
    lens = next(v for v in report["verdicts"] if v["lens"] == "evidence")
    assert lens["refuted"] and "lint fail (exit 4)" in lens["reason"]
    assert report["evidence"][0]["result"] == "fail"
    assert "required evidence: lint joins Verify" in err


def test_passing_evidence_lets_the_ai_route_through_and_merge_check_reads_ci_sarif(
        repo, agent, line_env, capsys):
    from keelspec.cli import main
    _require(repo,
             "    - id: lint\n      kind: command\n"
             "      command: python -c \"print('ok')\"\n"
             "    - id: semgrep\n      kind: sarif\n      path: results/semgrep.sarif\n"
             "      max_results: {warning: 0}\n", "lint, semgrep")
    line_env(agent(EDIT, CLEAN_OK))
    code, report, _ = _orchestrate(repo, capsys, "--branch")
    assert code == 0 and report["approval"]["route"] == "ai", report["approval"]
    by_id = {e["id"]: e for e in report["evidence"]}
    assert by_id["lint"]["result"] == "pass" and by_id["lint"]["bound"]["tree"]
    assert by_id["semgrep"]["result"] == "pending"

    ci = repo.parent / "ci"
    _git(repo.parent, "clone", "-q", "--branch", "keelspec/FEAT-x", str(repo), str(ci))
    capsys.readouterr()
    assert main(["-C", str(ci), "merge-check", "--base", "origin/main"]) == 1
    assert "required evidence 'semgrep' did not pass: no file" in capsys.readouterr().out

    (ci / "results").mkdir()
    subprocess.run(["python", "scan.py", "results/semgrep.sarif", "warning"], cwd=ci, check=True)
    assert main(["-C", str(ci), "merge-check", "--base", "origin/main"]) == 1
    assert "1 warning over the limit of 0" in capsys.readouterr().out

    subprocess.run(["python", "scan.py", "results/semgrep.sarif", "clean"], cwd=ci, check=True)
    assert main(["-C", str(ci), "merge-check", "--base", "origin/main", "--json"]) == 0
    info = json.loads(capsys.readouterr().out)
    assert {e["id"]: e["result"] for e in info["evidence"]} == {"lint": "pass",
                                                               "semgrep": "pass"}
    head = _git(ci, "rev-parse", "HEAD").strip()
    assert info["evidence"][1]["bound"] == {"commit": head}

    # The file must be for this commit: a new commit makes it stale.
    _git(ci, "commit", "-q", "--allow-empty", "-m", "later")
    assert main(["-C", str(ci), "merge-check", "--base", "origin/main"]) == 1
    assert "unbound" in capsys.readouterr().out


def test_keelspec_evidence_lists_required_evidence(repo, agent, line_env, capsys):
    from keelspec.cli import main
    _require(repo, "    - id: lint\n      kind: command\n"
                   "      command: python -c \"print('ok')\"\n", "lint")
    line_env(agent(EDIT, CLEAN_OK))
    code, _, _ = _orchestrate(repo, capsys, "--write")
    assert code == 0
    capsys.readouterr()
    main(["-C", str(repo), "evidence", "-o", "ev.json"])
    rec = json.loads((repo / "ev.json").read_text())
    [entry] = rec["required_evidence"]
    assert entry["feature"] == "FEAT-x" and entry["sources"][0]["id"] == "lint"
    assert "SECRET-FINDING-TEXT" not in json.dumps(rec)


def test_a_tier_without_required_evidence_is_unchanged(repo, agent, line_env, capsys):
    line_env(agent(EDIT, CLEAN_OK))
    code, report, err = _orchestrate(repo, capsys)
    assert code == 0 and "evidence" not in report
    assert "required evidence" not in err
    assert not any(v["lens"] == "evidence" for v in report["verdicts"])
    assert CONFIG                                       # the shared fixture's config
