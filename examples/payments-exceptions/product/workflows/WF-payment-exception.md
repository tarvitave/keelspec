---
id: WF-payment-exception
title: Payment exception handling
purpose: >-
  Take one exception case from intake to a repair, a return or a person: investigate,
  classify, and never move money without a payments ops lead's approval.
criticality: high
owner: payments-ops
status: building
inputs: [case_id]
start: open-case
steps:
  - id: open-case
    kind: tool
    tool: TOOL-case-management
    operation: get_case
    args: {case_id: "{input.case_id}"}
    outputs: [case_id, end_to_end_id, status, reason]
    next: investigate
  - id: investigate
    kind: agent
    agent: AGENT-payment-exceptions
    input: "Case {open-case.case_id}: pacs.002 {open-case.status} {open-case.reason} on {open-case.end_to_end_id}"
    next: classify
  - id: classify
    kind: decision
    agent: AGENT-payment-exceptions
    input: "{investigate.answer}"
    choices: {repair: lookup, return: note-return, escalate: escalate}
    outputs: [field, new_value]
  - id: lookup
    kind: tool
    tool: TOOL-payments-ledger
    operation: get_payment
    args: {end_to_end_id: "{open-case.end_to_end_id}"}
    outputs: [amount_minor, currency]
    next: size
  - id: size
    kind: rule
    rule: {arg: lookup.amount_minor, op: ">", value: 10000000}
    then: escalate
    else: approve-repair
  - id: approve-repair
    kind: human
    approvers: [payments-ops-lead]
    timeout: {hours: 4, next: escalate}
    approved: apply-repair
    rejected: escalate
  - id: apply-repair
    kind: tool
    tool: TOOL-case-management
    operation: propose_repair
    args:
      case_id: "{open-case.case_id}"
      field: "{classify.field}"
      new_value: "{classify.new_value}"
      amount_minor: "{lookup.amount_minor}"
    next: done
  - id: note-return
    kind: tool
    tool: TOOL-case-management
    operation: add_comment
    args: {case_id: "{open-case.case_id}", text: "Return to originator. {investigate.answer}"}
    next: done
  - id: escalate
    kind: handoff
    to: payments-ops-lead
  - id: done
    kind: end
budgets: {max_steps: 40, max_cost_usd: 1.00}
scenarios: [SCN-wf-ac04-return, SCN-wf-repair-approved, SCN-wf-repair-rejected, SCN-wf-approval-times-out, SCN-wf-large-repair-escalates, SCN-wf-unclear-escalates]
---
The workflow decides the path; the agent decides only inside `investigate` and, from
a closed set, at `classify`.

`apply-repair` is the only step that moves money (`propose_repair`), and the only way
to it is the `approved` branch of `approve-repair`. Remove that step, or route around
it, and `keelspec validate` fails with PAC-083. A repair over 100,000.00 (10,000,000
minor units) skips the approval and goes straight to a person.
