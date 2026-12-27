---
id: FEAT-approval-summary
title: "An approval request shows the arguments the tool's owner names, and nothing else"
status: shipped
outcome: OUT-governed-agents-reach-production
nfrs: [NFR-gateway-not-bypassable-by-claim]
customer_impact: high
data: pii
reversible: true
acceptance:
  - "A TOOL- operation may list `approval_summary`: the names of input arguments a person deciding an approval may see, such as `[pet_id, amount]`. An operation without one shows no arguments, as today. Nothing is shown by default."
  - "A TOOL- operation may also tag its input arguments by data class with `input_fields`, such as `{adopter_email: pii}`, the way `fields` tags its result. Each key must be a property in the operation's `input_schema`, and each class one of the tool's `data_classes`; anything else is a PAC-093 error."
  - "Each listed name must be a property in the operation's `input_schema` whose type is `string`, `integer`, `number` or `boolean`, or which has an `enum`. A name that is not there, or whose type is an object or an array, is a validation error with a new code, PAC-093, which names the tool, operation and argument."
  - "When a call needs approval, the request stores a `summary`: the listed arguments with the values the call was made with, and the names of the arguments it does not show. A string is cut to 80 characters and marked as cut. An argument listed but not supplied is shown as absent, never as an empty value."
  - "The summary is masked by the same redaction as a result. A listed argument tagged in the operation's `input_fields` with a data class that a redact policy covers for that call is shown as `[REDACTED:<class>]`. The approver never sees more than the agent's own policies would show the agent."
  - "The summary is built from the same arguments as the call's digest, at the moment the request is written. The gateway runs an approved call only when its digest matches, and `keelspec run --resume` runs the call it stored, so the values a person approved are the values that run. Changing the summary after the request is written does not change what runs: `keelspec approvals approve` refuses a request whose stored summary no longer matches the hash the request recorded when it was written."
  - "`keelspec approvals list`, `keelspec ui` and the gateway's `awaiting_approval` reply show the summary beside the tool, operation, policies and roles, and say which arguments are not shown."
  - "It works the same for approvals from `keelspec run` and from `keelspec gateway`."
  - "The summary is the only argument content in an approval file, and only for arguments a TOOL- file lists, so the list is reviewed in a pull request like any other change to the tool. Run records still hold no arguments or results (I-8)."
  - "`keelspec validate` warns, with a new code PAC-094, when a `require_approval` policy covers a `money` operation that lists no `approval_summary`: approvers of that call can see nothing about it."
  - "The pet store's `record_adoption` lists `approval_summary: [pet_id]`, and `refund_fee` lists `[adoption_id]`. `record_adoption` tags `adopter_name` and `adopter_email` as `pii` in `input_fields`. The course and `docs/gateway.md` no longer tell approvers to look elsewhere for the call; they explain what the list shows and why the adopter's name and email are not on it."
  - "Tests cover a shown argument, a masked one, a bad `input_fields` key or class, an unlisted one, a cut string, an absent argument, each PAC-093 case, the PAC-094 warning, a summary edited after the request was written, and both the run and gateway paths."
---
**The gap.** An approval request says which tool, operation, policies and roles are
involved, but not the call's arguments. The approver can see that the helper wants to
record an adoption and charge a fee, but not which pet, or how much a refund would
pay. `docs/gateway.md` tells teams to approve money operations only where the
approver can see the call some other way. That is the gateway's one open caveat.

**Why an allowlist, not redaction alone.** Approval files are meant to be committed:
the commit that fills in `approved_by` is the signature. Whatever an approver sees is
stored in git. Redaction masks only fields someone tagged, so an untagged argument
would land in git by default. An explicit list, kept in the TOOL- file and changed by
pull request, means nothing is stored that the tool's owner did not choose to show.
Redaction still applies on top, so a listed argument tagged `pii` in `input_fields`
stays masked when the agent's policies say so.

**What it can claim.** That the approver saw the listed arguments of this exact call,
masked as the agent's policies require. Not that those arguments are enough to decide
well: the tool's owner chooses the list.

**Out of scope.** Showing the conversation or the prompt behind the call, nested
objects and lists, Slack and other approval channels (their own feature, which will
show the same summary), and roles.

**Decided (2026-12-26).**

1. Input arguments get their own data-class tags, `input_fields`, separate from
   `fields`, which tags results. The summary is masked by `input_fields`.
2. PAC-094 is a warning, not an error, for `money` operations.
3. Strings in the summary are cut to 80 characters.
