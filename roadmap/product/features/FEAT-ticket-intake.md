---
id: FEAT-ticket-intake
title: Intake that turns GitHub Issues or Jira tickets into draft feature files
status: shipped
outcome: OUT-agent-changes-pass-risk-review
customer_impact: medium
data: internal
reversible: true
acceptance:
  - "`keelspec intake <issue URL | JIRA-KEY>` writes product/features/FEAT-<slug>.md with status `idea`, a link back to the ticket, and acceptance criteria as bare strings, and the result passes `keelspec validate`."
  - "Field mapping lives in product.config.yaml (an `intake:` block naming the target type and fields), so intake never writes a field the project's schema does not declare."
  - "Without `--draft`, intake is deterministic and sends ticket content to no model."
  - "The feature file is the source of truth. Each imported file records its ticket key and the ticket revision it was last synced from."
  - "`keelspec intake --sync` detects every ticket whose revision has moved and turns each change into a proposed edit to the feature file. `--apply` writes it only off the default branch, for a branch and pull request. The edit meets `keelspec validate` and a human merge like any other change."
  - "If the ticket and the file have both changed since the last sync, the sync shows both sides and stops for a person. It never picks a winner."
  - "Credentials come from the environment only (GH_TOKEN, JIRA_*), and no new runtime dependency is added."
---
**Shipped in 1.0.0, GitHub Issues and Jira.** `keelspec/intake.py`,
`tests/test_intake.py`. Sync produces a reviewed proposal: `--apply` writes the change
and is refused on the default branch, and the branch, commit and pull request are left
to the person or the CI job that runs it. Linear, the `--draft` model step, write-back
and a ready-made scheduled workflow moved to FEAT-ticket-intake-next.

**Already exists.** The `features` type with a required `acceptance` list, where bare
strings are allowed while drafting (PAC-900 fires only at `shipped`). `status: idea`.
ST-01 Understand reads the graph. ST-02 Disambiguate already has the questions file
and named approvals by role. The MCP server exposes the graph read-only, so an agent
can find valid ids instead of inventing them.

**Genuinely new.** Everything about tickets: the command, the three source clients
(start with GitHub Issues, then Linear, then Jira), the config mapping, re-import
behaviour, and the optional drafting step. Nothing in `keelspec/` touches an issue
tracker today.

**Decided (2026-11-16).** The feature file is the source of truth. A ticket is an input
channel: every change to it must reach the file, but only as a proposed change that
passes the gate and a human merge. That is product-as-code applied to intake, because
nothing becomes intent without a reviewed commit.
