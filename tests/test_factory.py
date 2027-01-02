"""The factory pieces: change review, AI approval of low-risk changes, merge-check,
the project's checks, `keelspec line` and its ledger, and kaizen.

External builders are faked by the same stand-in agent CLI as test_builders.py, and
every model station by the stub runner, so nothing here calls a model.
"""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys

import pytest
from test_builders import FAKE

from keelspec import approval, kaizen, line
from keelspec.checks import collect_artifacts, run_check
from keelspec.config import Delivery, EscalationRule, RiskTier
from keelspec.orchestration import RunReport, StubRunner, Verdict

CONFIG = """\
product_dir: product
output: build/product.generated.json
types:
  - name: features
    dir: features
    id_prefix: "FEAT-"
    fields: [status, risk]
delivery:
  risk_factors:
    risk: {high: 5}
  tiers:
    - name: high
      min_score: 5
      mutation_waived: no mutation tool in this fixture
    - name: light
      min_score: 0
      ai_approval: true
  escalate:
    - name: payments
      paths: ["src/payments/**"]
      reason: money moves here
"""


def _git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                           *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


@pytest.fixture()
def repo(tmp_path):
    from keelspec.cli import main
    root = tmp_path / "repo"
    (root / "product" / "features").mkdir(parents=True)
    (root / "src").mkdir()
    (root / "product" / "features" / "FEAT-x.md").write_text(
        "---\nid: FEAT-x\nstatus: ready\n---\n")
    (root / "product" / "features" / "FEAT-risky.md").write_text(
        "---\nid: FEAT-risky\nstatus: ready\nrisk: high\n---\n")
    (root / "src" / "app.py").write_text("def total(xs):\n    return sum(xs)\n")
    (root / "product.config.yaml").write_text(CONFIG)
    assert main(["-C", str(root), "build"]) == 0
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    _git(root, "branch", "-M", "main")
    return root


@pytest.fixture()
def agent(tmp_path, monkeypatch):
    script = tmp_path / "fake_agent.py"
    script.write_text(FAKE)
    plan = tmp_path / "plan.json"

    def configure(*actions):
        plan.write_text(json.dumps(list(actions)))
        monkeypatch.setenv("FAKE_PLAN", str(plan))
        return [sys.executable, str(script)]
    return configure


@pytest.fixture()
def line_env(monkeypatch):
    """A fake claude-code builder and stub critics; ``approve`` sets the approver."""
    import keelspec.builders as builders
    import keelspec.runners as runners

    def setup(cmd, *, approve=True):
        class Fake(builders.ClaudeCodeBuilder):
            def __init__(self, root, **kw):
                super().__init__(root, command=cmd, **kw)
        monkeypatch.setitem(builders.BUILDERS, "claude-code", Fake)
        monkeypatch.setattr(runners, "ClaudeRunner",
                            lambda *a, **k: StubRunner(approve=approve))
    return setup


CLEAN_OK = {"reply": '{"simplifications": [], "behaviour_preserved": true}'}


def _orchestrate(repo, capsys, *extra):
    from keelspec.cli import main
    capsys.readouterr()
    code = main(["-C", str(repo), "orchestrate", "FEAT-x", "--builder", "claude-code",
                 *extra])
    captured = capsys.readouterr()
    return code, json.loads(captured.out), captured.err


# ── the rules ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("path,glob,hit", [
    ("web/package.json", "package.json", True),
    ("requirements-dev.txt", "requirements*.txt", True),
    ("db/migrations/0001.py", "**/migrations/**", True),
    ("migrations/0001.py", "**/migrations/**", True),
    ("src/payments/fx/rates.py", "src/payments/**", True),
    ("src/paymentsx.py", "src/payments/**", False),
    ("src/a/b.py", "src/*.py", False),
])
def test_globs(path, glob, hit):
    assert approval.matches(path, glob) is hit


def test_the_change_review_reads_paths_and_size():
    delivery = Delivery(escalate=[EscalationRule(name="auth", paths=["src/auth/**"])],
                        max_diff_lines=10)
    change = {"files": {"src/auth/login.py": {}, "pyproject.toml": {}, "src/ok.py": {}},
              "added": 9, "removed": 3}
    out = approval.review(change, delivery, [".keelspec/", "product/"])
    assert {e["rule"] for e in out["escalations"]} == {"auth", "dependencies"}
    assert out["lines"] == 12 and out["max_diff_lines"] == 10
    assert approval.review({"files": {"pyproject.toml": {}}},
                           Delivery(escalate_defaults=False))["escalations"] == []


def _report(**kw):
    r = RunReport(feature="FEAT-x", status="proposed",
                  verdicts=[Verdict("correctness", False, "none", "ok")])
    for k, v in kw.items():
        setattr(r, k, v)
    return r


def test_eligibility_is_every_deterministic_condition():
    tier = RiskTier(name="light", ai_approval=True)
    change = {"files": {"src/a.py": {}}}
    ok = {"escalations": [], "protected": [], "lines": 4, "max_diff_lines": 300}
    assert approval.eligibility(_report(), tier, change, ok) == []
    assert approval.eligibility(_report(), RiskTier(name="std"), change, ok)
    assert approval.eligibility(_report(status="refuted"), tier, change, ok)
    assert approval.eligibility(_report(disambiguation=[{"q": 1}]), tier, change, ok)
    assert approval.eligibility(_report(), tier, None, ok)
    minor = _report(verdicts=[Verdict("security", True, "minor", "hm")])
    assert "even if not blocking" in approval.eligibility(minor, tier, change, ok)[0]
    abstained = _report(verdicts=[Verdict.benign("coverage", "timeout")])
    assert "did not answer" in approval.eligibility(abstained, tier, change, ok)[0]
    assert approval.eligibility(_report(), tier, change, {**ok, "lines": 301})


def test_the_approver_is_asked_only_when_eligible_and_can_only_refuse():
    tier = RiskTier(name="light", ai_approval=True)
    change = {"files": {"src/a.py": {}}}
    ok = {"escalations": [], "protected": [], "lines": 4, "max_diff_lines": 300}

    class Counting(StubRunner):
        def run(self, station, prompt, schema=None):
            assert station.id == "ST-08b"
            return super().run(station, prompt, schema)

    yes, no = Counting(approve=True), Counting(approve=False)
    assert approval.decide(_report(), tier, change, ok, runner=yes)["route"] == "ai"
    refused = approval.decide(_report(), tier, change, ok, runner=no)
    assert refused["route"] == "human" and "declined" in refused["reasons"][0]
    gated = approval.decide(_report(), RiskTier(name="std"), change, ok, runner=yes)
    assert gated["route"] == "human" and "approver" not in gated
    assert len(yes.calls) == 1                     # not asked when the gate said no

    class Broken:
        def run(self, *a):
            raise RuntimeError("down")
    assert approval.decide(_report(), tier, change, ok, runner=Broken())["route"] == "human"


# ── end to end ───────────────────────────────────────────────────────────────
def test_a_low_risk_change_is_ai_approved_branched_and_passes_merge_check(
        repo, agent, line_env, capsys):
    from keelspec.cli import main
    line_env(agent({"write": {"src/app.py": "def total(xs):\n    return sum(xs or [])\n"}},
                   CLEAN_OK))
    code, report, err = _orchestrate(repo, capsys, "--branch")
    assert code == 0
    assert report["approval"]["route"] == "ai", report["approval"]
    assert report["change"]["files"]["src/app.py"]["added"] == 1
    assert report["change"]["review"]["escalations"] == []
    assert "branch keelspec/FEAT-x" in err
    assert "or []" not in (repo / "src" / "app.py").read_text()    # your tree untouched

    log = _git(repo, "log", "-1", "--format=%B", "keelspec/FEAT-x")
    assert "KeelSpec-Run: FEAT-x-" in log
    files = _git(repo, "diff", "--name-only", "main", "keelspec/FEAT-x").split()
    assert "src/app.py" in files and any(f.startswith(".keelspec/runs/") for f in files)

    ci = repo.parent / "ci"                 # a fresh clone, as CI checks it out
    _git(repo.parent, "clone", "-q", "--branch", "keelspec/FEAT-x", str(repo), str(ci))
    capsys.readouterr()
    assert main(["-C", str(ci), "merge-check", "--base", "origin/main"]) == 0
    assert "may merge without a person's review" in capsys.readouterr().out

    # Someone changes the code after approval: a person reviews it now.
    (ci / "src" / "app.py").write_text("def total(xs):\n    return 42\n")
    _git(ci, "commit", "-qam", "tweak")
    capsys.readouterr()
    assert main(["-C", str(ci), "merge-check", "--base", "origin/main"]) == 1
    assert "changed after approval" in capsys.readouterr().out


def test_an_escalation_rule_routes_to_a_person_without_asking_the_agent(
        repo, agent, line_env, capsys):
    line_env(agent({"write": {"src/payments/pay.py": "X = 1\n",
                              "requirements.txt": "requests\n"}}, CLEAN_OK))
    code, report, _ = _orchestrate(repo, capsys)
    assert code == 0 and report["status"] == "proposed"
    assert report["approval"]["route"] == "human"
    assert "approver" not in report["approval"]
    rules = {e["rule"] for e in report["change"]["review"]["escalations"]}
    assert rules == {"payments", "dependencies"}


def test_the_approver_can_decline(repo, agent, line_env, capsys):
    line_env(agent({"write": {"src/app.py": "def total(xs):\n    return sum(xs or [])\n"}},
                   CLEAN_OK), approve=False)
    _, report, _ = _orchestrate(repo, capsys)
    assert report["approval"]["route"] == "human"
    assert report["approval"]["approver"]["approve"] is False


def test_merge_check_needs_a_trailer_and_an_ai_approval(repo, capsys):
    from keelspec.cli import main
    _git(repo, "checkout", "-qb", "hand")
    (repo / "src" / "app.py").write_text("X = 2\n")
    _git(repo, "commit", "-qam", "by hand")
    capsys.readouterr()
    assert main(["-C", str(repo), "merge-check", "--base", "main"]) == 1
    assert "names a run" in capsys.readouterr().out


# ── checks ───────────────────────────────────────────────────────────────────
def test_a_failing_full_check_refutes_and_the_fast_check_reaches_the_builder(
        repo, agent, line_env, capsys):
    cfg = (repo / "product.config.yaml").read_text() + (
        "  checks:\n"
        "    fast: python -c \"print('fast ran')\"\n"
        "    full: python -c \"import sys; sys.exit(3)\"\n")
    (repo / "product.config.yaml").write_text(cfg)
    _git(repo, "commit", "-qam", "checks")
    write = {"write": {"src/app.py": "def total(xs):\n    return sum(xs or [])\n"}}
    line_env(agent(write, CLEAN_OK, write, write, write))
    code, report, _ = _orchestrate(repo, capsys, "--max-repair", "1")
    assert code == 1
    checks = next(v for v in report["verdicts"] if v["lens"] == "checks")
    assert checks["refuted"] and "exit 3" in checks["reason"]
    develop = next(s for s in report["steps"] if s["station"] == "ST-04")
    assert "fast check passed" in develop["data"]["self_notes"]
    kinds = [r["kind"] for r in report["checks"]["results"]]
    assert "fast" in kinds and "full" in kinds


def test_e2e_artifacts_are_kept_with_hashes(tmp_path):
    work = tmp_path / "w"
    (work / "test-results").mkdir(parents=True)
    (work / "test-results" / "home.png").write_bytes(b"\x89PNG fake")
    kept = collect_artifacts(["test-results/**/*.png"], work, tmp_path / "evidence")
    assert kept[0]["path"] == "test-results/home.png" and len(kept[0]["sha256"]) == 64
    assert pathlib.Path(kept[0]["kept_as"]).read_bytes() == b"\x89PNG fake"
    assert not run_check("x", "python -c \"import sys; sys.exit(1)\"", work).ok


# ── the line ─────────────────────────────────────────────────────────────────
def test_the_line_runs_several_features_and_keeps_a_ledger(repo, agent, line_env, capsys):
    from keelspec.cli import main
    edit = {"write": {"src/app.py": "def total(xs):\n    return sum(xs or [])\n"}}
    line_env(agent(edit, CLEAN_OK, edit, CLEAN_OK))
    capsys.readouterr()
    code = main(["-C", str(repo), "line", "--status", "ready", "--builder", "claude-code",
                 "--parallel", "1", "--json"])
    ledger = json.loads(capsys.readouterr().out)
    assert code == 0
    assert ledger["features"]["FEAT-x"]["approval"] == "ai"
    assert ledger["features"]["FEAT-risky"]["approval"] == "human"     # high tier
    assert line.awaiting_review(ledger) == ["FEAT-risky"]
    assert main(["-C", str(repo), "line", "--reviewed", "FEAT-risky", "--by", "Dana"]) == 0
    assert line.load(repo)["features"]["FEAT-risky"]["status"] == "reviewed"


def test_review_capacity_holds_new_work(tmp_path):
    ran = []

    def run_one(feature):
        ran.append(feature)
        report = RunReport(feature=feature, status="proposed",
                           approval={"route": "human"})
        return 0, {"report": report, "saved": tmp_path / f"{feature}.json", "branch": ""}

    sup = line.Supervisor(tmp_path, run_one, parallel=1, review_capacity=2,
                          log=lambda m: None)
    ledger = sup.run(["FEAT-a", "FEAT-b", "FEAT-c"])
    assert ran == ["FEAT-a", "FEAT-b"]
    assert ledger["features"]["FEAT-c"]["status"] == "held"
    assert "review capacity" in line.render(ledger) or "held" in line.render(ledger)


def test_one_failing_feature_does_not_stop_the_line(tmp_path):
    def run_one(feature):
        if feature == "FEAT-bad":
            raise RuntimeError("boom")
        return 0, {"report": RunReport(feature=feature, status="refuted"),
                   "saved": None, "branch": ""}
    ledger = line.Supervisor(tmp_path, run_one, log=lambda m: None).run(
        ["FEAT-bad", "FEAT-ok"])
    assert ledger["features"]["FEAT-bad"]["status"] == "error"
    assert ledger["features"]["FEAT-ok"]["status"] == "refuted"


# ── kaizen ───────────────────────────────────────────────────────────────────
def test_kaizen_names_what_recurs_and_keeps_the_human_section(tmp_path):
    runs = tmp_path / ".keelspec" / "runs"
    runs.mkdir(parents=True)
    for i in range(3):
        (runs / f"FEAT-{i}-x.json").write_text(json.dumps({
            "feature": f"FEAT-{i}", "status": "refuted",
            "verdicts": [{"lens": "coverage", "refuted": True, "severity": "major"}],
            "triage": [{"cause": "requirement"}],
            "approval": {"route": "human"}}))
    path, found = kaizen.write(tmp_path)
    text = path.read_text()
    assert found["lens"] == {"coverage": 3}
    assert "**coverage** refuted 3 of 3" in text and "Test station" in text
    path.write_text(text.replace("- (date) what you changed", "- 2026-12-01 raised Test effort"))
    kaizen.write(tmp_path)
    assert "2026-12-01 raised Test effort" in path.read_text()


# ── the built-in builder in a worktree ───────────────────────────────────────
def test_the_built_in_builder_can_run_isolated(repo):
    from keelspec.builders import KeelSpecBuilder
    from keelspec.orchestration import BY_ID

    class Writes:
        def __init__(self, root):
            self.root = root
            self.after_write = None

        def run(self, station, prompt, schema=None):
            (self.root / "src" / "app.py").write_text("def total(xs):\n    return 0\n")
            return {"files_changed": ["src/app.py"], "diff_summary": "zeroed"}

    b = KeelSpecBuilder(repo, fallback=StubRunner(), coding_runner=Writes)
    out = b.run(BY_ID["ST-04"], "do it")
    assert out["files_changed"] == ["src/app.py"]
    change, patch = b.measure()
    assert change["files"]["src/app.py"]["removed"] == 1 and "return 0" in patch
    b.finish(None)
    assert "return sum" in (repo / "src" / "app.py").read_text()


# ── the Claude Code plugin ───────────────────────────────────────────────────
PLUGIN = pathlib.Path(__file__).resolve().parent.parent / "packaging" / "claude-code-plugin"


def test_the_plugin_manifests_parse_and_agree():
    plugin = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())
    market = json.loads((PLUGIN.parent.parent / ".claude-plugin" / "marketplace.json").read_text())
    assert market["plugins"][0]["name"] == plugin["name"] == "keelspec"
    assert json.loads((PLUGIN / ".mcp.json").read_text())["mcpServers"]["keelspec"]["args"] == ["mcp"]
    hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]["PostToolUse"]
    assert "check_spec.py" in hooks[0]["hooks"][0]["command"]


def test_the_hook_feeds_gate_findings_back_only_for_spec_edits(repo):
    import os

    def hook(path):
        event = json.dumps({"cwd": str(repo), "tool_input": {"file_path": str(path)}})
        env = {**os.environ, "PYTHONPATH": str(PLUGIN.parent.parent)}
        return subprocess.run([sys.executable, str(PLUGIN / "scripts" / "check_spec.py")],
                              input=event, capture_output=True, text=True, env=env)
    spec = repo / "product" / "features" / "FEAT-x.md"
    assert hook(spec).returncode == 0
    spec.write_text("---\nid: NOPE-x\n---\n")
    bad = hook(spec)
    assert bad.returncode == 2 and "PAC-010" in bad.stderr
    assert hook(repo / "src" / "app.py").returncode == 0      # not a spec: silent


def test_the_offline_demo_runs_end_to_end():
    """The /factory page shows this demo's output; keep the demo working."""
    import os
    demo = PLUGIN.parent.parent / "examples" / "factory-demo" / "run_demo.py"
    env = {**os.environ, "PYTHONPATH": str(PLUGIN.parent.parent)}
    out = subprocess.run([sys.executable, str(demo)], capture_output=True, text=True,
                         encoding="utf-8", env=env, timeout=300)
    assert out.returncode == 0, out.stdout[-2000:] + out.stderr[-2000:]
    assert "FEAT-copy-fix     proposed (AI-approved)" in out.stdout
    assert "escalation rule 'payments'" in out.stdout + out.stderr
    assert "may merge without a person's review" in out.stdout
    assert "file(s) changed after approval: src/receipts.py" in out.stdout
