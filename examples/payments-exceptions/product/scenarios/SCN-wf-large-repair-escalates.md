---
id: SCN-wf-large-repair-escalates
title: A repair over the limit skips approval and goes to a person
workflow: WF-payment-exception
input: {case_id: "88121"}
fixtures:
  TOOL-case-management.get_case: {case_id: "88121", end_to_end_id: E2E-77F, status: RJCT, reason: AC04}
  TOOL-payments-ledger.get_payment: {end_to_end_id: E2E-77F, amount_minor: 25000000, currency: EUR, remittance: "INV-2231"}
  TOOL-iso20022-parser.explain_status:
    code: AC04
    name: ClosedAccountNumber
    meaning: "Account number specified has been closed on the bank of account's books."
    plain: "The creditor's account is a closed account; the payment cannot be credited and should be returned or redirected."
decisions: {classify: {choice: repair, field: creditor.account, new_value: "DE89370400440532013000"}}
expect:
  path: [open-case, investigate, classify:repair, lookup, size:then, escalate]
  must_not_call: [TOOL-case-management.propose_repair]
  outcome: handed_off
tags: [money, limit]
---
