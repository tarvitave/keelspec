---
id: FEAT-ticket-intake-next
title: "Ticket intake, next: Linear, a --draft step, write-back and a scheduled sync"
status: idea
outcome: OUT-agent-changes-pass-risk-review
customer_impact: medium
data: internal
reversible: true
acceptance:
  - "`keelspec intake LIN-123` imports a Linear issue exactly as GitHub Issues and Jira tickets are imported, with credentials from LINEAR_API_KEY."
  - "With `--draft`, a model proposes acceptance criteria and writes what it could not determine as ST-02 questions in .keelspec/disambiguations/, rather than inventing answers. It never fills in an approval."
  - "Write-back to the ticket is limited to a link to the feature file and its status. The ticket never overrides the file."
  - "A ready-made workflow runs the sync on a schedule or from a tracker webhook, and the result is identical either way: a branch and pull request, never a write to the default branch."
---
Split from FEAT-ticket-intake on 2026-12-08, when GitHub Issues and Jira intake had
shipped. The rule from that feature stands: the feature file is the source of truth,
and a ticket is an input channel whose changes reach the file only as a reviewed
pull request.
