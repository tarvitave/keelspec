"""Improve the line from what it keeps getting wrong.

`keelspec runs` reports numbers. This turns them into a short list of things to
change, written to ``.keelspec/kaizen.md``: the lens that refutes most often, the
triage cause that keeps coming back, the check that keeps failing, the escalation
rule that keeps routing work to people, the reasons the AI approver declines. Each
finding comes with the place to make the change (a station's brief, a tier, a check,
the spec template), because a recurring failure is a defect in the line, not in the
run that hit it.

The file has a section for people: ``## Changes we made``. Write what you changed
and when; regenerating the file keeps that section exactly as you left it, so the
log of improvements and the evidence that prompted them sit side by side.
"""
from __future__ import annotations

import pathlib
from collections import Counter

from .metrics import load_runs

MARK = "## Changes we made"

ADVICE = {
    "lens:correctness": "Design and Develop miss the criteria. Tighten the acceptance "
                        "criteria in the spec template, or add a `fast` check that "
                        "exercises them.",
    "lens:coverage": "Tests do not resolve the criteria. Strengthen the Test station's "
                     "brief, or make `checks.full` run with coverage on the changed code.",
    "lens:security": "Add the recurring finding to a rule or constraint the brief carries, "
                     "so Design sees it before Develop writes code.",
    "lens:reproduce": "Failure semantics are underspecified. Add retries, idempotency and "
                      "rollback to the spec template's required fields.",
    "lens:integrity": "Changes break the process around them. Link features to the "
                      "workflows and rules they sit in, so the brief carries them.",
    "lens:slop": "The critic keeps finding duplication, hidden failures or hollow tests. "
                 "Have a tier block the matching slop signals, so the builder repairs "
                 "them before Verify asks a model.",
    "lens:slop-signals": "Changes keep tripping a blocked slop signal. Name the existing "
                         "helpers in the brief (delivery.context) so the builder reuses "
                         "them instead of copying.",
    "lens:checks": "The builder finishes with failing checks. Add a `fast` check so it "
                   "sees breakage on every edit, not at the end.",
    "lens:e2e": "The running app disagrees with the tests. Add the failing journey to "
                "the unit or integration suite so `fast` catches it.",
    "lens:policy": "Agent specs keep failing the policy lens. Review the agent template's "
                   "default ceilings and tool grants.",
    "cause:requirement": "Specs reach the line underspecified. Make Disambiguate blocking "
                         "for this tier, or add required fields to the feature type.",
    "cause:design": "The Architect's approach keeps failing review. Raise Design's effort, "
                    "or require a design review approver for this tier.",
    "cause:dependency": "Work starts before what it depends on exists. Add a `depends_on` "
                        "reference and a validator that refuses to orchestrate early.",
    "cause:environment": "Test data or tooling is inadequate. Fix the environment once; "
                         "every run pays for it until you do.",
    "cause:implementation": "Repairs succeed eventually. If rounds run out, raise "
                            "`max_repair` for this tier or give Develop a fast check.",
    "cause:model": "The task exceeds the builder. Split the feature, or use a stronger "
                   "builder for this tier.",
    "cause:business_decision": "The spec leaves decisions open. Answer them in the spec "
                               "before orchestrating.",
}


def findings(runs: list[dict], *, last: int = 50) -> dict:
    runs = runs[-last:]
    lens = Counter()
    for run in runs:
        for name in {v.get("lens") for v in run.get("verdicts") or []
                     if v.get("refuted") and v.get("severity") in ("blocker", "major")}:
            lens[name] += 1
    causes = Counter(t.get("cause") for run in runs for t in run.get("triage") or []
                     if t.get("cause"))
    checks = Counter(r.get("kind") for run in runs
                     for r in (run.get("checks") or {}).get("results") or []
                     if not r.get("ok"))
    escalations = Counter(e.get("rule") for run in runs
                          for e in ((run.get("change") or {}).get("review") or {})
                          .get("escalations") or [])
    approvals = Counter((run.get("approval") or {}).get("route") for run in runs
                        if run.get("approval"))
    declined = [((run.get("approval") or {}).get("approver") or {}).get("reasoning", "")
                for run in runs
                if (run.get("approval") or {}).get("approver")
                and not run["approval"]["approver"].get("approve")]
    return {"runs": len(runs), "lens": dict(lens), "causes": dict(causes),
            "checks": dict(checks), "escalations": dict(escalations),
            "approvals": dict(approvals), "declined": declined[-5:]}


def render(found: dict, kept: str = "") -> str:
    n = found["runs"] or 1
    out = ["# Kaizen: what the line keeps getting wrong", "",
           f"Generated by `keelspec kaizen` from the last {found['runs']} run(s) in "
           "`.keelspec/runs/`. Regenerate it any time; the last section is yours and "
           "is kept.", ""]
    items = []
    for name, count in sorted(found["lens"].items(), key=lambda kv: -kv[1]):
        items.append((count, f"**{name}** refuted {count} of {found['runs']} runs "
                             f"({100 * count // n}%).", ADVICE.get(f"lens:{name}", "")))
    for cause, count in sorted(found["causes"].items(), key=lambda kv: -kv[1]):
        items.append((count, f"Triage blamed **{cause}** {count} time(s).",
                      ADVICE.get(f"cause:{cause}", "")))
    for kind, count in sorted(found["checks"].items(), key=lambda kv: -kv[1]):
        items.append((count, f"The `{kind}` check failed {count} time(s).",
                      ADVICE.get(f"lens:{'checks' if kind == 'full' else kind}", "")
                      if kind != "fast" else
                      "Builders break the fast check often. Look at what they break "
                      "first; it is usually a missing instruction in the brief."))
    for rule, count in sorted(found["escalations"].items(), key=lambda kv: -kv[1]):
        items.append((count, f"Escalation rule **{rule}** sent {count} change(s) to a "
                             "person.",
                      "Expected for risky paths. If these changes were routine, narrow "
                      "the rule's paths in `delivery.escalate`; do not drop the rule."))
    out.append("## What to change")
    out.append("")
    if not items:
        out.append("Nothing recurs yet. Run the line more; this needs evidence.")
    for i, (_, what, advice) in enumerate(sorted(items, key=lambda x: -x[0])[:10], 1):
        out.append(f"{i}. {what}" + (f" {advice}" if advice else ""))
    out.append("")
    routes = found["approvals"]
    if routes:
        out.append("## Approval")
        out.append("")
        out.append(f"- AI-approved: {routes.get('ai', 0)}; routed to a person: "
                   f"{routes.get('human', 0)}.")
        for reason in found["declined"]:
            out.append(f"- the approver declined: {reason[:240]}")
        out.append("")
    out.append(MARK)
    out.append("")
    out.append(kept.strip() or "- (date) what you changed in the line, and which finding "
                               "above prompted it")
    return "\n".join(out) + "\n"


def write(root: str | pathlib.Path, *, last: int = 50) -> tuple[pathlib.Path, dict]:
    path = pathlib.Path(root) / ".keelspec" / "kaizen.md"
    kept = ""
    if path.exists():
        text = path.read_text(encoding="utf-8")
        if MARK in text:
            kept = text.split(MARK, 1)[1]
    found = findings(load_runs(root), last=last)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(found, kept), encoding="utf-8", newline="\n")
    return path, found
