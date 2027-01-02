---
id: FEAT-response-projection
title: "Response projection: callers ask for the fields they need, and get nothing else"
status: shipped
outcome: OUT-governed-agents-reach-production
nfrs: [NFR-gateway-not-bypassable-by-claim]
customer_impact: medium
data: financial
reversible: true
acceptance:
  - "An operation whose result is JSON accepts an optional `_fields` argument: a list of dotted paths (`customer.id`, `items[].amount_minor`). The result keeps those paths and drops everything else."
  - "`keelspec gateway` adds `_fields` to the input schema it offers for each operation, and `keelspec run` offers it to the agent in the same way, from the same code."
  - "`_fields` is removed before the call is decided and before it is sent. The tool server never sees it, the policy engine decides on the real arguments, and an approval matches the same call with or without it."
  - "Projection runs before redaction and the size limit. Redaction still applies to every field that remains, so asking for a field never returns it unredacted."
  - "A path that matches nothing is ignored, and the result says which requested paths were not found. Without `_fields`, the result is the same as today."
  - "A result that is not JSON is returned unchanged, with a note that `_fields` was ignored."
  - "A TOOL- operation with `projection: false` does not offer `_fields`, for results that must be read whole (a document, a signed payload)."
  - "The run record stores the number of fields requested and the result's size before and after projection. It stores no field paths or values (I-8)."
---
**Why.** Uber's gateway lets the model list the paths it wants, GraphQL-style, and trims
the response to them. Its reason was context size. KeelSpec has a second one: a field
the agent never asked for is a field it cannot leak. Projection narrows what reaches the
model before redaction decides what is hidden.

**Why after the tool, not instead of it.** The tool server returns its normal response
and the gateway trims it. No tool changes, and a projection bug can only return less
data, never more: redaction and the size limit still run on what remains.

**What it does not do.** It is not a query language: no filters, no renaming, no joins.
It does not let a caller ask a tool for fields the tool would not return.

**Decided (2027-01-01).**

- Paths use `.` and `[]`, and `*` matches every element or key. A list is also crossed
  without `[]`, so `items.amount_minor` works too.
- A `_fields` that is not a list of strings refuses the call before it is decided: the
  caller asked for less, and running the call would return more than it asked for.
- A `_fields` sent to an operation with `projection: false` is still taken out, so the
  tool never sees an argument it did not declare, and the result notes it was ignored.
- An operation whose own `input_schema` declares `_fields` keeps it as the tool's
  argument, and is not offered projection.
- A `projection` value that is not `true` or `false` is PAC-030.

**Still open.** Should a TOOL- operation be able to declare a default projection, so
an agent that never asks still gets a small result? Not in this release.
