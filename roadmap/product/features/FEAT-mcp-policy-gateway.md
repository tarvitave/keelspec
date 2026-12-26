---
id: FEAT-mcp-policy-gateway
title: "`keelspec gateway`: KeelSpec policies in front of tools, for agents built in any framework"
status: shipped
outcome: OUT-governed-agents-reach-production
nfrs: [NFR-gateway-not-bypassable-by-claim]
customer_impact: high
data: financial
reversible: true
acceptance:
  - "`keelspec gateway AGENT-x` is an MCP server, over stdio or HTTP, that offers exactly the operations AGENT-x declares and passes permitted calls to the tool servers its TOOL- files name."
  - "Each gateway process serves one agent, fixed when it starts. A client cannot choose or change which agent's policies apply."
  - "Every call is decided by the policy engine `keelspec run` and `policy explain` use: deny beats approval beats redact beats allow, and no matching policy means deny. A denied call never reaches the tool server."
  - "The gateway refuses to start on a bundle that is stale or fails validation (PAC-079), or when a tool server's operations differ from its TOOL- file (PAC-073)."
  - "A call that needs approval does not run. The client gets a result saying it is waiting, with a request id. The request appears in `keelspec approvals list` and in `keelspec ui`."
  - "An approval covers one call: the same tool, operation and arguments, used once, before it expires. Changed arguments need a new approval. A second attempt after the approval is used is a new request."
  - "The MCP interface has no tool that approves or rejects. Only `keelspec approvals`, `keelspec ui` or a holder of the approver token can decide."
  - "If the tool call times out after approval, the approval counts as used and the record says the outcome is unknown. The gateway does not retry a write or money operation."
  - "Results pass through the same redaction and size limit as `keelspec run` before the client sees them."
  - "Each session writes a run record of calls, decisions and outcomes with no arguments or results (I-8). The approval request stores a keyed digest of the arguments, so equal calls can be matched without storing them."
  - "Over HTTP on anything but loopback a caller token is required, and it must differ from the approver token, as for `serve`."
  - "If the gateway cannot decide or cannot write its record, the call is refused."
  - "`examples/` has a working agent in a framework other than KeelSpec's runtime using the gateway, with a test that a denied operation and an unapproved money operation never reach the tool server."
---
**The gap.** KeelSpec's policies decide calls only when KeelSpec runs the agent. A team
whose agent is already built in LangGraph, Mastra or their own code would have to move
it to `keelspec run` to benefit. Most will not.

**What exists already.** The policy engine is pure functions over the bundle. The MCP
client checks each tool server for drift. Approval files, redaction and run records are
in place. The new parts are the MCP server side, approvals that outlive a single
session, and matching an approval to one exact call.

**What it does not do.** It sees tool calls, not prompts or answers, so it cannot
enforce an agent's token or cost budget. It is not an identity provider and it stores no
credentials: each tool server still reads its own (docs/integrations.md). It does not
replace a network gateway, and can sit behind one.

**A limit to show people.** The approver must be able to see what they are approving.
Today's approval request names the tool and operation and leaves out the arguments. A
redacted approval summary is already on the backlog, and this feature needs it before
anyone should approve money operations through it.

**Decided (2026-12-24), when it was built.**

1. An unused approval lasts one hour from when it is signed, set per gateway with
   `--approval-ttl`.
2. The client asks again by making the same call. MCP's own way of reporting
   long-running work is not used yet: a call waiting on a person can wait for days,
   longer than a client holds a request open.
3. One process per agent, as written. A team running dozens of agents runs dozens of
   small processes; one process serving many agents would let a client's choice of
   agent decide whose policies apply, which this design rules out.

The redacted approval summary is still on the backlog. Until it exists, the approver
sees the tool, operation, policies and roles, not the arguments (docs/gateway.md).
