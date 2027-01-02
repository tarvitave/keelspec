"""The factory demo as a library: one run of the line over a throwaway repository.

`run_demo.py` prints it for a terminal; the keelspec.com playground calls `run()`
with a visitor's settings and draws the result. Both run the same real KeelSpec code:
worktrees, the change review, escalation rules, the project's checks, AI approval,
branches, the line's ledger, `merge-check` and `kaizen`.

Only the models are scripted. The builder is a stand-in for the `claude` CLI that
makes a fixed edit per feature, and the critics and the approver are KeelSpec's
offline stub runner. A visitor chooses settings, never commands: the config is
written here from checked values, and the checks it runs are fixed.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap

TITLES = {
    "FEAT-copy-fix": "Say 'payment' not 'pmt' in receipts",
    "FEAT-fx-rounding": "Round FX amounts half-even",
    "FEAT-card-limits": "Daily card spending limit",
}

EDITS = {
    "FEAT-copy-fix": {"src/receipts.py": 'def label():\n    return "payment"\n'},
    "FEAT-fx-rounding": {"src/payments/fx.py":
                         "from decimal import ROUND_HALF_EVEN, Decimal\n\n\n"
                         "def round_minor(x):\n"
                         "    return int(Decimal(x).quantize(Decimal(1), ROUND_HALF_EVEN))\n"},
    "FEAT-card-limits": {"src/payments/limits.py": "DAILY_LIMIT_MINOR = 50_000\n"},
}

# What the demo does when nobody changes anything: one change for the AI approver,
# one escalated by a rule, one for a person because of its tier.
DEFAULTS = {
    "risk": {"FEAT-copy-fix": "low", "FEAT-fx-rounding": "low", "FEAT-card-limits": "high"},
    "ai_approval": True,
    "max_diff_lines": 300,
    "escalate": ["src/payments/**"],
    "approver": "yes",
    "dependency": False,
    "tamper": True,
}

GLOB = re.compile(r"^[A-Za-z0-9_.*-][A-Za-z0-9_./*-]{0,79}$")
MAX_GLOBS = 6


def check(params: dict | None) -> tuple[dict, list[str]]:
    """The settings to run with, and what was wrong with the ones given.

    Anything missing takes its default. Anything malformed is refused, not guessed.
    """
    p = json.loads(json.dumps(DEFAULTS))
    errors: list[str] = []
    params = params or {}
    if not isinstance(params, dict):
        return p, ["settings must be an object"]
    unknown = sorted(set(params) - set(DEFAULTS))
    if unknown:
        errors.append(f"unknown setting(s): {', '.join(unknown)}")
    risk = params.get("risk", {})
    if not isinstance(risk, dict) or set(risk) - set(TITLES) or \
            any(v not in ("low", "high") for v in risk.values()):
        errors.append("risk maps each feature to 'low' or 'high'")
    else:
        p["risk"].update(risk)
    for key in ("ai_approval", "dependency", "tamper"):
        if key in params:
            if not isinstance(params[key], bool):
                errors.append(f"{key} is true or false")
            else:
                p[key] = params[key]
    if "max_diff_lines" in params:
        n = params["max_diff_lines"]
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= 1000:
            errors.append("max_diff_lines is a whole number from 1 to 1000")
        else:
            p["max_diff_lines"] = n
    if "approver" in params:
        if params["approver"] not in ("yes", "no"):
            errors.append("approver is 'yes' or 'no'")
        else:
            p["approver"] = params["approver"]
    if "escalate" in params:
        globs = params["escalate"]
        if not isinstance(globs, list) or len(globs) > MAX_GLOBS or not all(
                isinstance(g, str) and GLOB.match(g) and ".." not in g for g in globs):
            errors.append(f"escalate is a list of up to {MAX_GLOBS} relative path patterns "
                          "(letters, digits, . _ - / and *)")
        else:
            p["escalate"] = list(dict.fromkeys(globs))
    return p, errors


def config_text(p: dict) -> str:
    """product.config.yaml for these settings. Every value in it was checked."""
    lines = ["product_dir: product", "output: build/product.generated.json", "types:",
             "  - name: features", "    dir: features", '    id_prefix: "FEAT-"',
             "    fields: [title, status, risk]", "delivery:", "  risk_factors:",
             "    risk: {high: 5}", "  tiers:", "    - name: high", "      min_score: 5",
             '      mutation_waived: "a demo repository with no mutation tool"',
             "    - name: light", "      min_score: 0",
             f"      ai_approval: {'true' if p['ai_approval'] else 'false'}"]
    if p["escalate"]:
        lines += ["  escalate:", "    - name: payments",
                  "      paths: [" + ", ".join(json.dumps(g) for g in p["escalate"]) + "]",
                  "      reason: money moves here"]
    lines += [f"  max_diff_lines: {p['max_diff_lines']}", "  review_capacity: 4",
              "  checks:", "    fast: python -m compileall -q src",
              "    full: python -m unittest discover -s tests -q"]
    return "\n".join(lines) + "\n"


def edits(p: dict) -> dict:
    out = json.loads(json.dumps(EDITS))
    if p["dependency"]:
        out["FEAT-copy-fix"]["requirements.txt"] = "httpx>=0.27\n"
    return out


# A stand-in for `claude -p --output-format json`: makes the fixed edit for the
# feature named in the prompt, and answers the Clean station honestly.
FAKE_AGENT = textwrap.dedent('''
    import json, os, pathlib, re, sys
    if "--version" in sys.argv:
        print("scripted stand-in for the claude CLI"); sys.exit(0)
    prompt = sys.stdin.read()
    edits = json.loads(pathlib.Path(os.environ["KEELSPEC_DEMO_EDITS"]).read_text())
    if "You are the Cleaner" in prompt:
        reply = '{"simplifications": [], "behaviour_preserved": true}'
    else:
        feature = re.search(r"'(FEAT-[a-z-]+)'", prompt).group(1)
        for path, content in edits.get(feature, {}).items():
            p = pathlib.Path(path); p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content)
        reply = '{"diff_summary": "made the change for ' + feature + '"}'
    print(json.dumps({"type": "result", "is_error": False, "result": reply,
                      "total_cost_usd": 0.0, "num_turns": 1}))
''')


def git(cwd, *args) -> str:
    return subprocess.run(["git", "-c", "user.name=demo", "-c",
                           "user.email=demo@example.invalid", "-c", "init.defaultBranch=main", *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout


def keelspec(transcript: list, step: str, *args: str) -> tuple[int, str]:
    """Run one keelspec command in this process; keep what it printed."""
    from keelspec.cli import main
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = main(list(args))
        except SystemExit as exc:
            code = int(exc.code or 0)
    shown = [a for a in args if a not in ("-C",) and not os.path.isabs(a)]
    transcript.append({"step": step, "command": "keelspec " + " ".join(shown),
                       "code": code, "output": buf.getvalue()})
    return code, buf.getvalue()


def setup(root: pathlib.Path, p: dict) -> None:
    (root / "product" / "features").mkdir(parents=True)
    for fid, title in TITLES.items():
        (root / "product" / "features" / f"{fid}.md").write_text(
            f"---\nid: {fid}\ntitle: {title}\nstatus: ready\nrisk: {p['risk'][fid]}\n---\n")
    (root / "src" / "payments").mkdir(parents=True)
    (root / "src" / "receipts.py").write_text('def label():\n    return "pmt"\n')
    (root / "src" / "payments" / "__init__.py").write_text("")
    (root / "requirements.txt").write_text("")
    (root / "tests").mkdir()
    (root / "tests" / "test_receipts.py").write_text(
        "import sys, unittest\nsys.path.insert(0, 'src')\nimport receipts\n\n\n"
        "class T(unittest.TestCase):\n    def test_label(self):\n"
        "        self.assertTrue(receipts.label())\n")
    (root / "product.config.yaml").write_text(config_text(p))
    (root / ".gitignore").write_text("__pycache__/\n")
    from keelspec.cli import main
    with contextlib.redirect_stdout(io.StringIO()):
        main(["-C", str(root), "build"])
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "the product, before the line runs")
    git(root, "branch", "-M", "main")


def scripted_models(tmp: pathlib.Path, p: dict) -> None:
    import keelspec.builders as builders
    import keelspec.runners as runners
    from keelspec.orchestration import StubRunner

    agent = tmp / "stand_in_agent.py"
    agent.write_text(FAKE_AGENT)
    plan = tmp / "edits.json"
    plan.write_text(json.dumps(edits(p)))

    class StandIn(builders.ClaudeCodeBuilder):
        def __init__(self, root, **kw):
            super().__init__(root, command=[sys.executable, str(agent)], **kw)

    os.environ["KEELSPEC_DEMO_EDITS"] = str(plan)
    builders.BUILDERS["claude-code"] = StandIn
    says_yes = p["approver"] == "yes"
    runners.ClaudeRunner = lambda *a, **k: StubRunner(approve=says_yes)


def _features(root: pathlib.Path) -> list[dict]:
    out = []
    for path in sorted((root / ".keelspec" / "runs").glob("*.json")):
        run = json.loads(path.read_text())
        approval = run.get("approval") or {}
        change = run.get("change") or {}
        out.append({
            "feature": run["feature"], "title": TITLES.get(run["feature"], ""),
            "status": run.get("status"), "tier": (run.get("risk") or {}).get("tier"),
            "files": sorted(change.get("files") or {}),
            "lines": change.get("added", 0) + change.get("removed", 0),
            "route": approval.get("route") or "human",
            "approver": approval.get("approver"),
            "reasons": list(approval.get("reasons") or []),
            "checks": [{"kind": c["kind"], "ok": c["ok"]}
                       for c in (run.get("checks") or {}).get("results", [])]})
    order = list(TITLES)
    return sorted(out, key=lambda f: order.index(f["feature"]) if f["feature"] in order else 99)


def run(params: dict | None = None) -> dict:
    """One run of the line with these settings. Raises ValueError on bad settings."""
    p, errors = check(params)
    if errors:
        raise ValueError("; ".join(errors))
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="keelspec-factory-demo-"))
    root = tmp / "shop"
    transcript: list[dict] = []
    result: dict = {"settings": p, "config": config_text(p), "transcript": transcript,
                    "merge_check": None, "tamper": None, "reviewed": None}
    try:
        setup(root, p)
        scripted_models(tmp, p)
        R = str(root)

        keelspec(transcript, "line", "-C", R, "line", "--status", "ready",
                 "--builder", "claude-code", "--branch", "--parallel", "3")
        result["features"] = feats = _features(root)

        ai = next((f for f in feats if f["route"] == "ai"), None)
        if ai:
            ci = tmp / "ci"
            git(tmp, "clone", "-q", "--branch", f"keelspec/{ai['feature']}", R, str(ci))
            keelspec(transcript, "merge-check", "-C", str(ci), "merge-check",
                               "--base", "origin/main")
            mc = json.loads(keelspec([], "", "-C", str(ci), "merge-check", "--base",
                                     "origin/main", "--json")[1])
            result["merge_check"] = {"feature": ai["feature"], "ok": mc["ok"],
                                     "reasons": mc["reasons"]}
            if p["tamper"] and ai["files"]:
                target = ci / ai["files"][0]
                target.write_text(target.read_text() + "# one more tweak\n")
                git(ci, "commit", "-qam", "one more tweak")
                keelspec(transcript, "tamper", "-C", str(ci), "merge-check",
                         "--base", "origin/main")
                mc = json.loads(keelspec([], "", "-C", str(ci), "merge-check", "--base",
                                         "origin/main", "--json")[1])
                result["tamper"] = {"feature": ai["feature"], "file": ai["files"][0],
                                    "ok": mc["ok"], "reasons": mc["reasons"]}

        person = next((f for f in feats if f["route"] != "ai" and f["status"] == "proposed"),
                      None)
        if person:
            keelspec(transcript, "reviewed", "-C", R, "line", "--reviewed",
                     person["feature"], "--by", "Dana Ops")
            result["reviewed"] = person["feature"]
        result["ledger"] = keelspec(transcript, "ledger", "-C", R, "line")[1]
        keelspec(transcript, "kaizen", "-C", R, "kaizen")
        result["kaizen"] = (root / ".keelspec" / "kaizen.md").read_text()
    finally:
        for entry in transcript:       # temporary paths mean nothing to a reader
            for long in (str(root), str(tmp / "ci"), str(tmp)):
                entry["output"] = entry["output"].replace(long + os.sep, "").replace(long, ".")
        shutil.rmtree(tmp, ignore_errors=True)
    return result
