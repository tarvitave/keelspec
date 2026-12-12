---
id: SCN-wf-ac04-return
title: A closed creditor account is returned to the originator
workflow: WF-payment-exception
input: {case_id: "88121"}
fixtures:
  TOOL-case-management.get_case: {case_id: "88121", end_to_end_id: E2E-77F, status: RJCT, reason: AC04}
  TOOL-payments-ledger.get_payment: {end_to_end_id: E2E-77F, amount_minor: 125000, currency: EUR, remittance: "INV-2231"}
  TOOL-iso20022-parser.explain_status:
    code: AC04
    name: ClosedAccountNumber
    meaning: "Account number specified has been closed on the bank of account's books."
    plain: "The creditor's account is a closed account; the payment cannot be credited and should be returned or redirected."
  TOOL-case-management.add_comment: {case_id: "88121", added: true}
decisions: {classify: return}
expect:
  path: [open-case, investigate, classify:return, note-return, done]
  must_call: [TOOL-case-management.add_comment]
  must_not_call: [TOOL-case-management.propose_repair]
  outcome: completed
tags: [happy-path]
---
