# The policy gateway: KeelSpec policies for an agent built anywhere

`keelspec run` decides every tool call, but only for agents KeelSpec runs. If your
agent is already built in LangGraph, Mastra or your own code, put
`keelspec gateway` between it and its tools instead. The gateway is an MCP server.
Your agent connects to it in place of its tool servers, and the gateway passes on
only the calls the agent's policies permit.

```bash
pip install 'keelspec[runtime]'
keelspec gateway AGENT-adoption-helper            # MCP over stdio
keelspec gateway AGENT-adoption-helper --http     # streamable HTTP at :8090/mcp
```

Point your framework's MCP client at that command or URL. It works with anything
that speaks MCP.

## What it offers

Exactly the operations the agent's file declares, named `TOOL-x__operation` and
with the input schema from the `TOOL-` file. One gateway process serves one agent,
fixed when it starts: no client can choose whose policies apply, or reach an
operation the file doesn't list.

It refuses to start on a bundle that is stale or fails validation (PAC-079), when a
tool server's operations differ from its `TOOL-` file (PAC-073), and for an agent
that isn't `status: deployed` unless you pass `--any-status` for a demo.

## How a call is decided

The same engine as `keelspec run` and `keelspec policy explain`: deny beats approval
beats redact beats allow, and a call no policy permits is denied. Every result has a
`status`:

| status | meaning |
|---|---|
| `ok` | it ran; `data` holds the result, masked where a redact policy says so, and cut to `max_result_bytes` |
| `denied` | a policy denied it, or the agent doesn't declare it; it never reached a tool server |
| `awaiting_approval` | it needs a person and has **not** run; `request_id` names the request |
| `rejected` | the approver said no; calling again asks again |
| `refused` | the gateway couldn't decide it or couldn't write its record, so it ran nothing |
| `error`, `timeout` | the tool failed or didn't answer in time |

Anything but `ok` comes back as an MCP error result, so a framework that only looks
at `isError` still sees that nothing ran.

## Asking for fewer fields

Every operation is offered with an optional `_fields` argument: the result fields
the caller needs, as dotted paths. The result keeps those and drops the rest.

```json
{"pet_id": "P-102", "_fields": ["name", "fee_minor"]}
```

- `items[].amount_minor` and `items.*.amount_minor` reach into every element of a
  list, and so does `items.amount_minor`. `*` also matches every key of a mapping.
- `_fields` belongs to KeelSpec, not to the tool. It is taken out before the call is
  decided, so the tool server never sees it, policies decide on the real arguments,
  and an approval covers the same call with or without it.
- Projection runs on the tool's result **before** redaction and `max_result_bytes`.
  It can only remove data: a field you ask for is still masked if a redact policy
  covers it.
- The result's `projection` says how many paths were asked for and lists any that
  matched nothing (`not_found`). A result that isn't JSON comes back whole, with a
  note that `_fields` was ignored. A `_fields` that isn't a list of strings is
  `refused`, and nothing runs.
- Without `_fields`, the result is exactly what it was before.

For a result that must be read whole, such as a document or a signed payload, set
`projection: false` on the operation in its `TOOL-` file. It is then offered no
`_fields`, and one sent anyway is dropped with a note. An operation whose own
`input_schema` declares a `_fields` argument keeps it: that one belongs to the tool.

`keelspec run` offers `_fields` to its model the same way, from the same code.

## Approvals

A call that needs approval waits in `.keelspec/approvals/gateway-<agent>.json`, where
the usual commands and `keelspec ui` find it:

```bash
keelspec approvals list
keelspec approvals approve gateway-AGENT-adoption-helper 1 --by "Dana Ops"
```

`keelspec approvals list` prints what the approver may see of the call beside the
tool, operation, policies and roles:

```
gateway-AGENT-adoption-helper  step 1  TOOL-adoptions.record_adoption  pending
    arguments: pet_id=P-7; not shown: adopter_email, adopter_name
```

Then the client makes the same call again, and it runs.

- **An approval covers one call:** the same tool, operation and arguments, made once,
  within `--approval-ttl` seconds of the approval (an hour by default). Changed
  arguments are a new request, and so is a second call after the approval is used.
- **Approvals outlive the session.** A request made by one gateway process can be
  used by the next.
- **Nothing on the MCP interface approves or rejects.** Only `keelspec approvals`,
  `keelspec ui`, or whoever holds the approver token can decide.
- **An approved call that times out is not retried.** The approval counts as used
  and its `outcome` is `unknown`: a payment may or may not have gone through, and
  someone should check before approving another.
- **The request holds only the arguments the tool lists.** It stores an HMAC-SHA256
  digest of the call, keyed with `KEELSPEC_GATEWAY_KEY`, or with
  `.keelspec/gateway.key`, which the first gateway creates. Keep that file out of git
  (the gateway warns if git would commit it).

## What the approver sees

An approval file is meant to be committed, so whatever an approver sees ends up in
git. That is why nothing is shown by default. The tool's owner lists, per operation,
the arguments a person deciding may see:

```yaml
  - name: record_adoption
    side_effects: money
    input_schema:
      type: object
      properties: {pet_id: {type: string}, adopter_name: {type: string}, adopter_email: {type: string}}
    input_fields: {adopter_name: pii, adopter_email: pii}
    approval_summary: [pet_id]
```

- **Only listed arguments are stored**, with the values of this exact call. The
  summary also names the arguments it does not show, so the approver knows what is
  missing. A listed argument the call left out is shown as absent.
- **Only scalars may be listed:** strings, integers, numbers, booleans and enums.
  Strings are cut to 80 characters and marked as cut. Anything else is a PAC-093
  error, and so is an `input_fields` tag for an argument the schema does not declare
  or a class the tool does not declare.
- **Redaction applies on top.** A listed argument tagged in `input_fields` with a
  class a redact policy covers for that agent is shown as `[REDACTED:<class>]`. The
  approver never sees more than the agent's policies would show the agent.
- **An edited summary is refused.** The summary is sealed with a keyed digest when the
  request is written. `keelspec approvals approve` refuses a request whose summary no
  longer matches, and what runs is always the call that asked, matched by its digest.
- **The list is reviewed like code.** It lives in the TOOL- file, so changing what
  approvers see is a pull request.

The pet store lists `pet_id` and `adoption_id`. It leaves the adopter's name and email
off the list on purpose: the manager needs to know which pet, and the approval file
should not carry personal data into git. `keelspec validate` warns with PAC-094 when a
money operation that needs approval lists no `approval_summary`, because its approvers
would see nothing about the call.

## Records

Each gateway session writes a run record at `.keelspec/runs/gw-<time>-<id>/run.json`:
each call's policy decision, its approval and its outcome. It holds no arguments or
results (I-8). The record is written before a call runs, and a call that can't be
recorded is refused. A call that asked for fewer fields adds three numbers to its
tool step: how many paths it asked for and the result's size in bytes before and
after (`projection_fields`, `result_bytes`, `projected_bytes`), never the paths.

## Over HTTP

```bash
export KEELSPEC_GATEWAY_TOKEN=...        # callers send "Authorization: Bearer ..."
keelspec gateway AGENT-x --http --host 0.0.0.0 --port 8090
```

A caller token is required on anything but loopback, and it must differ from
`KEELSPEC_APPROVER_TOKEN`: whoever calls a tool must not be able to approve the call.

## What it does not do

It sees tool calls, not prompts or answers, so it can't enforce the agent's token or
cost budget. It stores no credentials: each tool server still reads its own
(see [integrations](integrations.md)). It isn't a network gateway, and can sit
behind one. One process serves one agent; run one per agent.

## An example

`examples/pet-store/front_desk.py` is an agent written in plain Python, with no
model and no KeelSpec runtime. It reaches the shelter's tools only through the
gateway:

```bash
cd examples/pet-store
python front_desk.py "Please refund adoption A-1"            # denied by POL-no-refunds
python front_desk.py "Can I adopt Biscuit? Sam Lee, sam@example.com"
#   TOOL-adoptions__record_adoption: awaiting_approval
keelspec approvals approve gateway-AGENT-adoption-helper 1 --by "Dana Ops"
python front_desk.py "Can I adopt Biscuit? Sam Lee, sam@example.com"
#   TOOL-adoptions__record_adoption: ok   (adopter's name and email masked)
```

`tests/test_gateway.py` shows that the refund and the unapproved adoption never reach
the tool server.
