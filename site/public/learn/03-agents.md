---
title: Lesson 3: An AI agent, its tools and its policies — Learn KeelSpec
description: The adoption helper, the two MCP tools it may call, and the policies that decide every call before it runs.
url: https://keelspec.com/learn/03-agents.html
---
# An AI agent, its tools and its policies

The adoption helper, the two MCP tools it may call, and the policies that decide every call before it runs.

`product/agents/AGENT-adoption-helper.md` declares an AI agent: what it is
for, the tools it may use, the policies that govern it, its budgets and an owner. Its
instructions are the markdown below the YAML.

## Tools are specs too

A tool is an MCP server, and its spec lists every operation with its side effect:
`read`, `write` or `money`. The pet store has two:

- `TOOL-catalog`: `list_pets` and `get_pet` (read),
 `add_note` (write). No personal data.
- `TOOL-adoptions`: `record_adoption` and `refund_fee`, both
 `money`. It holds the adopter's name and email, tagged `pii`.

Why two? A tool that handles personal data must say which fields are personal, and
the redaction policy masks them. An operation that tags no fields has its whole result
masked, because KeelSpec cannot tell what is safe to show. When this example had one
tool, the helper could not even read the pet list. Keeping personal data in its own
tool is the fix, and usually the better design.

## Policies

```
POL-allow-reads               allow      every read operation
POL-allow-notes               allow      TOOL-catalog.add_note
POL-adoption-needs-approval   approval   TOOL-adoptions.record_adoption, by shelter-manager
POL-no-refunds                deny       TOOL-adoptions.refund_fee
POL-adopter-privacy           redact     pii fields in any result
```

Anything no policy allows is denied, and no allow can outrank a deny. The policy
engine runs before every tool call, in code, and a denied call never reaches the
tool.

```
# May the adoption helper refund a fee? Ask the policy engine.
pet-store $ keelspec policy explain AGENT-adoption-helper TOOL-adoptions refund_fee '{"adoption_id": "A-1"}'
{
  "agent": "AGENT-adoption-helper",
  "call": "TOOL-adoptions.refund_fee",
  "side_effects": "money",
  "decision": {
    "effect": "deny",
    "policy_ids": [
      "POL-no-refunds"
    ],
    "reason": "denied by POL-no-refunds",
    "redact_classes": [],
    "approvers": []
  },
...
# And record an adoption?
pet-store $ keelspec policy explain AGENT-adoption-helper TOOL-adoptions record_adoption '{"pet_id": "P-101", "adopter_name": "Sam Lee", "adopter_email": "sam@example.com"}'
{
  "agent": "AGENT-adoption-helper",
  "call": "TOOL-adoptions.record_adoption",
  "side_effects": "money",
  "decision": {
    "effect": "require_approval",
    "policy_ids": [
      "POL-adoption-needs-approval"
    ],
    "reason": "TOOL-adoptions.record_adoption needs approval by shelter-manager",
    "redact_classes": [
      "pii"
    ],
    "approvers": [
...
# Start both MCP servers and compare them with their TOOL- specs:
pet-store $ keelspec tools check
keelspec tools: 2 server(s) checked, 0 PAC-073 finding(s), 0 unreachable
pet-store $ keelspec inventory
# Agent inventory

Derived by `keelspec inventory` from the agent, tool, policy, scenario and workflow artifacts. Regenerate it; do not edit it.

| id | owner | criticality | status | strongest_side_effect | money_operations | approvers | data_classes | simulation | workflows |
|---|---|---|---|---|---|---|---|---|---|
| AGENT-adoption-helper | shelter-manager | medium | building | money | TOOL-adoptions.record_adoption (approval), TOOL-adoptions.refund_fee (deny) | shelter-manager | public, pii, financial | not simulated | WF-adoption |
...
```

`keelspec tools check` starts both servers in `shelter_server/` and checks
that each one offers exactly the operations its spec declares (PAC-073). A server that
grows an undeclared operation fails the check. `keelspec inventory` is the register
a risk team asks for: every agent, its owner, its money operations and what guards
them.

## Try it yourself

1. Ask the policy engine about `TOOL-catalog add_note` with
 `'{"pet_id": "P-101", "text": "hi"}'`. Which policy allows it?
1. Add an operation to `shelter_server/server.py` without adding it to
 `TOOL-catalog.md`, and run `keelspec tools check`.

The adoption helper is an AI agent, declared in a spec. Before it calls any tool, KeelSpec's policy engine decides whether it may. Let's ask it directly.

May the helper refund a fee? Deny, by POL-no-refunds. Not because the server refuses: the server would happily do it. The guarantee lives in the spec.

May it record an adoption? Require approval, by the shelter manager. And personal data in the result is masked.

tools check starts the two real MCP servers and compares what they offer with what their specs declare. And the inventory is the register an auditor asks for: owner, risk, every operation that moves money, and what guards it.

[Back to the front page](/)
