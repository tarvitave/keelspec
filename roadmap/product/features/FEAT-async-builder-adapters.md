---
id: FEAT-async-builder-adapters
title: Asynchronous builder adapters at ST-04 Develop (Devin, Copilot coding agent)
status: shipped
outcome: OUT-agent-changes-pass-risk-review
nfrs: [NFR-external-builder-contained]
customer_impact: medium
data: financial
reversible: true
acceptance:
  - "Devin and Copilot coding agent run as asynchronous adapters: open the task, wait with a timeout for the branch or PR, fetch its diff, and abstain cleanly on timeout."
  - "The Develop result is computed from the fetched diff, never from the agent's report, and a diff touching protected paths fails Develop, as for the local adapters."
  - "The run record names the builder and the remote task or PR it came from."
  - "AI-GOVERNANCE.md's data table lists what leaves the machine and to whom for each adapter."
  - "No new runtime dependency: the adapters call each service's HTTP API with the standard library, with credentials from the environment."
---
Split from FEAT-builder-adapters on 2026-12-08, when its local adapters (Claude Code,
Codex) had shipped. These two do not fit a synchronous `run()` call: the work happens
on the vendor's side and comes back as a branch or pull request, so the adapter has to
wait, fetch and measure. KeelSpec still never handles the vendor's credentials beyond
reading them from the environment.
