---
name: run-line
description: Run features down the KeelSpec line (orchestrate one, or keelspec line for several), read the ledger, and explain who must approve each proposed change. Use when asked to build, ship or check the status of KeelSpec features.
argument-hint: "[FEAT-id ... | --status ready]"
---

KeelSpec's line builds a feature in stations: Understand, Disambiguate (a human
gate), Design, Develop, Clean, Test, Verify (critics that try to refute the change),
Triage, then a report. You run it; you do not replace any station, and you never
merge anything.

- One feature: `keelspec orchestrate FEAT-x --builder claude-code --branch`
  (`--dry-run` exercises the pipeline without calling a model).
- Several: `keelspec line FEAT-a FEAT-b` or `keelspec line --status ready`. Each
  runs in its own git worktree; `.keelspec/ledger.json` tracks them. With no ids,
  `keelspec line` prints the ledger.
- If a run stops with `blocked`, a person must answer the questions or sign the
  approvals in `.keelspec/disambiguations/<id>.json`. Show them the file. Do not
  answer on their behalf.

Who approves a proposed change is recorded on the run (`approval.route`):

- `ai`: the change review found it low risk (its tier allows `ai_approval`, no
  escalation rule hit, under the diff-size limit, every critic answered and none
  refuted, every check passed) and the AI approver agreed. CI may merge it once
  `keelspec merge-check` passes.
- `human`: list `approval.reasons` for the user. Those are why a person must review.

When the user has reviewed a proposal, `keelspec line --reviewed FEAT-x --by NAME`
frees review capacity. `keelspec kaizen` writes `.keelspec/kaizen.md`: what the line
keeps getting wrong, and where to change it.

Do not edit `.keelspec/` records, the product specs, CI configuration or
`product.config.yaml` to change an outcome.

$ARGUMENTS
