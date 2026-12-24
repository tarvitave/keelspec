---
id: WF-adoption
title: Adoption request
purpose: >-
  Take one adoption request from the form to a recorded adoption, a declined request
  or a person: screen it, check the fee, and never charge a fee without the shelter
  manager's approval.
criticality: medium
owner: shelter-manager
status: building
inputs: [pet_id, adopter_name, adopter_email, note]
start: lookup
steps:
  - id: lookup
    kind: tool
    tool: TOOL-catalog
    operation: get_pet
    args: {pet_id: "{input.pet_id}"}
    outputs: [pet_id, name, species, fee_minor]
    next: screen
  - id: screen
    kind: agent
    agent: AGENT-adoption-helper
    input: "Adoption request for {lookup.name} ({lookup.pet_id}, a {lookup.species}) from {input.adopter_name}: {input.note}"
    next: decide
  - id: decide
    kind: decision
    agent: AGENT-adoption-helper
    input: "{screen.answer}"
    choices: {approve: fee-check, decline: note-decline, escalate: escalate}
  - id: fee-check
    kind: rule
    rule: {arg: lookup.fee_minor, op: ">", value: 50000}
    then: escalate
    else: approve-adoption
  - id: approve-adoption
    kind: human
    approvers: [shelter-manager]
    timeout: {hours: 24, next: escalate}
    approved: record
    rejected: note-decline
  - id: record
    kind: tool
    tool: TOOL-adoptions
    operation: record_adoption
    args:
      pet_id: "{lookup.pet_id}"
      adopter_name: "{input.adopter_name}"
      adopter_email: "{input.adopter_email}"
    next: done
  - id: note-decline
    kind: tool
    tool: TOOL-catalog
    operation: add_note
    args: {pet_id: "{lookup.pet_id}", text: "Request declined. {screen.answer}"}
    next: done
  - id: escalate
    kind: handoff
    to: shelter-manager
  - id: done
    kind: end
budgets: {max_steps: 30, max_cost_usd: 0.50}
scenarios: [SCN-wf-adoption-approved, SCN-wf-request-declined, SCN-wf-manager-rejects, SCN-wf-expensive-pet-escalates, SCN-wf-approval-times-out, SCN-wf-helper-unsure-escalates]
---
The workflow decides the path; the helper decides only inside `screen` and, from a
closed set, at `decide`.

`record` is the only step that charges a fee, and the only way to it is the
`approved` branch of `approve-adoption`. Route around that step and `keelspec
validate` fails with PAC-083. A pet whose fee is over $500.00 (50,000 minor units)
skips the approval and goes straight to the manager.
