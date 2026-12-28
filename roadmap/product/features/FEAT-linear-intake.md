---
id: FEAT-linear-intake
title: Linear issues as an intake source, alongside GitHub Issues and Jira
status: shipped
outcome: OUT-agent-changes-pass-risk-review
customer_impact: medium
data: internal
reversible: true
acceptance:
  - "`keelspec intake <Linear issue URL>` and `keelspec intake linear:ENG-42` import a Linear issue exactly as GitHub issues and Jira tickets are imported: the same draft feature, the same criteria parsing and the same sync record."
  - "A bare key goes to whichever of Jira and Linear is configured. With both configured it is refused as ambiguous, and the message says to write `linear:` or `jira:`."
  - "`--sync` follows a Linear issue through its URL, so a later change reaches the file only as a proposed edit."
  - "Credentials come from the environment only (LINEAR_API_KEY, or LINEAR_OAUTH_TOKEN sent as a bearer token); a missing or rejected credential, or an issue that does not exist, fails with a message and writes nothing."
  - "Standard library HTTP only, and no ticket content is sent to a model."
---
Split from FEAT-ticket-intake-next, which keeps `--draft`, write-back and the
scheduled sync. `keelspec/intake.py` (`_fetch_linear`, one GraphQL query for
`identifier title description url updatedAt`), `tests/test_intake.py`. A GraphQL
`errors` array is treated as a failure even when the response is HTTP 200.
