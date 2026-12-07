"""The factory, offline, in about a minute: three features, three different outcomes.

    pip install -e ".[runtime]"        # from the repository root
    python examples/factory-demo/run_demo.py

It builds a small git repository in a temporary directory and runs the real
KeelSpec code over it: worktrees, the change review, escalation rules, the
project's checks, AI approval, branches, `keelspec line` and its ledger,
`keelspec merge-check` and `keelspec kaizen`.

Only the models are scripted, and it says so: the builder is a stand-in for the
`claude` CLI that makes a fixed edit per feature, and the critics and the approver
are KeelSpec's offline stub runner (the approver says yes when asked). What the demo
shows is what the deterministic parts decide, which is the point: the approver is
only ever asked about the change the gate already found low risk.

Nothing outside the temporary directory is touched, and no model is called.
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import textwrap

FEATURES = {
    # a copy fix: low risk, one line, AI approval allowed by its tier
    "FEAT-copy-fix": ("---\nid: FEAT-copy-fix\ntitle: Say 'payment' not 'pmt' in receipts\n"
                      "status: ready\nrisk: low\n---\n"),
    # a rounding change in the payments module: low tier, but an escalation rule fires
    "FEAT-fx-rounding": ("---\nid: FEAT-fx-rounding\ntitle: Round FX amounts half-even\n"
                         "status: ready\nrisk: low\n---\n"),
    # a new spending limit: high-risk tier, a person always approves
    "FEAT-card-limits": ("---\nid: FEAT-card-limits\ntitle: Daily card spending limit\n"
                         "status: ready\nrisk: high\n---\n"),
}

EDITS = {
    "FEAT-copy-fix": {"src/receipts.py": 'def label():\n    return "payment"\n'},
    "FEAT-fx-rounding": {"src/payments/fx.py":
                         "from decimal import ROUND_HALF_EVEN, Decimal\n\n\n"
                         "def round_minor(x):\n"
                         "    return int(Decimal(x).quantize(Decimal(1), ROUND_HALF_EVEN))\n"},
    "FEAT-card-limits": {"src/payments/limits.py": "DAILY_LIMIT_MINOR = 50_000\n"},
}

CONFIG = """\
product_dir: product
output: build/product.generated.json
types:
  - name: features
    dir: features
    id_prefix: "FEAT-"
    fields: [title, status, risk]
delivery:
  risk_factors:
    risk: {high: 5}
  tiers:
    - name: high
      min_score: 5
    - name: light
      min_score: 0
      ai_approval: true
  escalate:
    - name: payments
      paths: ["src/payments/**"]
      reason: money moves here
  max_diff_lines: 300
  review_capacity: 4
  checks:
    fast: python -m compileall -q src
    full: python -m unittest discover -s tests -q
"""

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
                           "user.email=demo@example.invalid", *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout


def say(text: str) -> None:
    print(f"\n\033[1m{text}\033[0m" if sys.stdout.isatty() else f"\n{text}", flush=True)


def keelspec(*args: str) -> int:
    from keelspec.cli import main
    print("$ keelspec " + " ".join(args), flush=True)
    return main(list(args))


def setup(root: pathlib.Path, tmp: pathlib.Path) -> None:
    (root / "product" / "features").mkdir(parents=True)
    for fid, text in FEATURES.items():
        (root / "product" / "features" / f"{fid}.md").write_text(text)
    (root / "src" / "payments").mkdir(parents=True)
    (root / "src" / "receipts.py").write_text('def label():\n    return "pmt"\n')
    (root / "src" / "payments" / "__init__.py").write_text("")
    (root / "tests").mkdir()
    (root / "tests" / "test_receipts.py").write_text(
        "import sys, unittest\nsys.path.insert(0, 'src')\nimport receipts\n\n\n"
        "class T(unittest.TestCase):\n    def test_label(self):\n"
        "        self.assertTrue(receipts.label())\n")
    (root / "product.config.yaml").write_text(CONFIG)
    (root / ".gitignore").write_text("__pycache__/\n")
    from keelspec.cli import main
    main(["-C", str(root), "build"])
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "the product, before the line runs")
    git(root, "branch", "-M", "main")


def scripted_models(tmp: pathlib.Path) -> None:
    import keelspec.builders as builders
    import keelspec.runners as runners
    from keelspec.orchestration import StubRunner

    agent = tmp / "stand_in_agent.py"
    agent.write_text(FAKE_AGENT)
    plan = tmp / "edits.json"
    plan.write_text(json.dumps(EDITS))

    class StandIn(builders.ClaudeCodeBuilder):
        def __init__(self, root, **kw):
            super().__init__(root, command=[sys.executable, str(agent)], **kw)

    os.environ["KEELSPEC_DEMO_EDITS"] = str(plan)
    builders.BUILDERS["claude-code"] = StandIn
    runners.ClaudeRunner = lambda *a, **k: StubRunner(approve=True)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="keelspec-factory-demo-"))
    root = tmp / "shop"
    try:
        setup(root, tmp)
        scripted_models(tmp)

        say("1. Three features are ready. Run them down the line together, each in its "
            "own worktree, and put each proposal on a branch.")
        keelspec("-C", str(root), "line", "--status", "ready", "--builder", "claude-code",
                 "--branch", "--parallel", "1")

        say("2. Why each one went where it did (from the run records):")
        for path in sorted((root / ".keelspec" / "runs").glob("*.json")):
            run = json.loads(path.read_text())
            approval = run.get("approval") or {}
            change = run.get("change") or {}
            print(f"  {run['feature']}: tier {run['risk'].get('tier')}, "
                  f"{len(change.get('files') or {})} file(s), "
                  f"{change.get('added', 0) + change.get('removed', 0)} line(s) -> "
                  f"{'AI approver' if approval.get('route') == 'ai' else 'a person'}")
            for reason in approval.get("reasons") or []:
                print(f"      - {reason}")
            if approval.get("route") == "ai":
                checks = ", ".join(f"{c['kind']} {'passed' if c['ok'] else 'FAILED'}"
                                   for c in (run.get("checks") or {}).get("results", []))
                print(f"      - checks: {checks}")

        say("3. CI on the AI-approved pull request: merge-check re-derives everything "
            "from the branch itself.")
        ci = tmp / "ci"
        git(tmp, "clone", "-q", "--branch", "keelspec/FEAT-copy-fix", str(root), str(ci))
        keelspec("-C", str(ci), "merge-check", "--base", "origin/main")

        say("4. Someone pushes one more commit after approval. A person reviews it now.")
        (ci / "src" / "receipts.py").write_text('def label():\n    return "PAYMENT!"\n')
        git(ci, "commit", "-qam", "one more tweak")
        keelspec("-C", str(ci), "merge-check", "--base", "origin/main")

        say("5. A reviewer finishes with the payments change; the ledger frees the slot.")
        keelspec("-C", str(root), "line", "--reviewed", "FEAT-fx-rounding", "--by", "Dana Ops")
        keelspec("-C", str(root), "line")

        say("6. What the line keeps getting wrong, and where to change it:")
        keelspec("-C", str(root), "kaizen")
        print(textwrap.indent((root / ".keelspec" / "kaizen.md").read_text().strip(), "  | "))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    say("Done. Nothing outside a temporary directory was touched, and no model was called.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
