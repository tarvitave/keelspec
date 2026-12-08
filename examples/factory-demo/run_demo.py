"""The factory, offline, in under a minute: three features, three different outcomes.

    pip install -e ".[runtime]"        # from the repository root
    python examples/factory-demo/run_demo.py

It builds a small git repository in a temporary directory and runs the real
KeelSpec code over it: worktrees, the change review, escalation rules, the
project's checks, AI approval, branches, `keelspec line` and its ledger,
`keelspec merge-check` and `keelspec kaizen`. `factory_demo.py` does the work; the
keelspec.com playground runs the same code with a visitor's settings.

Only the models are scripted, and it says so: the builder is a stand-in for the
`claude` CLI that makes a fixed edit per feature, and the critics and the approver
are KeelSpec's offline stub runner (the approver says yes when asked). What the demo
shows is what the deterministic parts decide, which is the point: the approver is
only ever asked about the change the gate already found low risk.

Nothing outside the temporary directory is touched, and no model is called.
"""
from __future__ import annotations

import pathlib
import sys
import textwrap

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import factory_demo

STEPS = {
    "line": "1. Three features are ready. Run them down the line together, each in its "
            "own worktree, and put each proposal on a branch.",
    "merge-check": "3. CI on the AI-approved pull request: merge-check re-derives "
                   "everything from the branch itself.",
    "tamper": "4. Someone pushes one more commit after approval. A person reviews it now.",
    "reviewed": "5. A reviewer finishes with a change; the ledger frees the slot.",
    "kaizen": "6. What the line keeps getting wrong, and where to change it:",
}


def say(text: str) -> None:
    print(f"\n\033[1m{text}\033[0m" if sys.stdout.isatty() else f"\n{text}", flush=True)


def why(features: list[dict]) -> None:
    say("2. Why each one went where it did (from the run records):")
    for f in features:
        print(f"  {f['feature']}: tier {f['tier']}, {len(f['files'])} file(s), "
              f"{f['lines']} line(s) -> "
              f"{'AI approver' if f['route'] == 'ai' else 'a person'}")
        for reason in f["reasons"]:
            print(f"      - {reason}")
        if f["route"] == "ai":
            print("      - checks: " + ", ".join(
                f"{c['kind']} {'passed' if c['ok'] else 'FAILED'}" for c in f["checks"]))


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    result = factory_demo.run()
    for entry in result["transcript"]:
        if entry["step"] in STEPS:
            say(STEPS[entry["step"]])
        print(f"$ {entry['command']}")
        if entry["step"] == "kaizen":
            print(textwrap.indent(result["kaizen"].strip(), "  | "))
        else:
            print(entry["output"].rstrip())
        if entry["step"] == "line":
            why(result["features"])
    say("Done. Nothing outside a temporary directory was touched, and no model was called.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
