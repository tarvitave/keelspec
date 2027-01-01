---
id: FEAT-gateway-tool-discovery
title: "Tool discovery in the gateway: four tools in place of a long tool list"
status: idea
outcome: OUT-governed-agents-reach-production
nfrs: [NFR-gateway-not-bypassable-by-claim]
customer_impact: medium
data: financial
reversible: true
acceptance:
  - "`keelspec gateway AGENT-x --discovery` offers four tools in place of the agent's operations: `find_tools` (a query, returning names and one-line descriptions), `list_tools` (one TOOL-'s operations), `get_tool_schema` (one operation's input schema and description) and `call_tool` (a name and arguments)."
  - "Discovery can only find the operations AGENT-x declares. It never widens what the agent can call: an operation AGENT-x does not declare cannot be found or called, whatever name is passed."
  - "`call_tool` is decided exactly as a direct call: the same policy engine, approvals, redaction, size limit and record. A call through `call_tool` and the same call made directly get the same decision."
  - "The run record names the real tool and operation for each `call_tool`, not `call_tool`. Discovery calls (`find_tools`, `list_tools`, `get_tool_schema`) are recorded by count, with no queries stored (I-8)."
  - "`find_tools` searches the names and descriptions in the TOOL- files on disk, with a deterministic keyword ranking. It calls no model and no network, and the same query on the same bundle gives the same order."
  - "An operation that no linked policy permits (PAC-071) is not returned by `find_tools`, because it would always be denied. It can still be named in `get_tool_schema` and `call_tool`, which deny it as today."
  - "Without `--discovery` the gateway offers the agent's operations directly, as today."
  - "The gateway prints a hint at start-up when an agent declares more than 40 operations and `--discovery` is off."
---
**Why.** Uber's Omni MCP puts one endpoint in front of all its servers, with four tools
to find a server, list its tools, fetch a schema and call one, because putting thousands
of tool definitions in a model's context costs tokens and hurts tool choice. KeelSpec's
gateway serves one agent, so its lists are smaller, but an agent that reaches a CRM, a
ticketing system and a payments API can still declare a hundred operations. Sending all
of them in every request is the cost Uber was avoiding.

**What stays the same.** One process still serves one agent, fixed when it starts.
Discovery is a different way of offering the same declared operations, not a way to
reach other agents' tools. Every guarantee of FEAT-mcp-policy-gateway holds for calls
made through `call_tool`, and the tests check the two paths give the same decision.

**What it does not do.** It does not search across agents, servers the agent does not
declare, or a company-wide registry. That is Uber's registry, and it belongs in a
platform, not in KeelSpec.

**Open questions.**

1. Is 40 operations the right point for the start-up hint?
2. Should `keelspec run` offer the same four tools to its own agents, or is discovery a
   gateway feature only?
3. Uber found a CLI that writes results to files (their Code Mode) works better than MCP
   for coding agents. Is a `keelspec tools call` command worth adding for that case, with
   the same decisions and record as the gateway?
