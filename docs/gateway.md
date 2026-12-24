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

## Approvals

A call that needs approval waits in `.keelspec/approvals/gateway-<agent>.json`, where
the usual commands and `keelspec ui` find it:

```bash
keelspec approvals list
keelspec approvals approve gateway-AGENT-adoption-helper 1 --by "Dana Ops"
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
- **The request holds no arguments.** It stores an HMAC-SHA256 digest of the call,
  keyed with `KEELSPEC_GATEWAY_KEY`, or with `.keelspec/gateway.key`, which the first
  gateway creates. Keep that file out of git (the gateway warns if git would commit
  it).

**A limit to know about.** An approval request shows the tool, the operation, the
policies and the roles, but not the arguments, so the approver can't yet see which
pet or how much from KeelSpec alone. Until the redacted approval summary on the
backlog is built, approve money operations only where the approver can see the call
some other way, such as in the system the agent is acting for.

## Records

Each gateway session writes a run record at `.keelspec/runs/gw-<time>-<id>/run.json`:
each call's policy decision, its approval and its outcome. It holds no arguments or
results (I-8). The record is written before a call runs, and a call that can't be
recorded is refused.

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
