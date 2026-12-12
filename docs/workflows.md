# Governed workflows

A payments exception is not one agent. It is intake, then investigation, then a
decision, an approval, an action and a hand-off. A `WF-` artifact declares that
sequence as a graph of steps. `keelspec validate` checks every path through the
graph before anything runs, and `keelspec simulate` walks each path a scenario
describes.

```yaml
# product.config.yaml
presets: [agents, workflows]    # workflows builds on agents and needs it
```

## The rule

**The workflow decides the path. Agents decide only inside a step.**

No planner agent picks the next step. Where a model has to choose, the choice is a
`decision` step with a closed set of choices declared in the file, and each choice
routes to a step named in the file. Every path a run can take is therefore visible
in the spec, so it can be checked and tested.

## Steps

| kind | what it does | who decides | needs |
|---|---|---|---|
| `agent` | one governed run of an `AGENT-`, with its own tools and policies | the model, inside the step | `agent`, `next` |
| `decision` | the model picks one of `choices`, and may fill declared `outputs`. It is offered no tools | the model, from a closed set | `agent`, `choices` |
| `rule` | a deterministic branch: `rule` is a condition in the same form as a policy's `when` | code | `rule`, `then`, `else` |
| `tool` | one direct call to `tool.operation`, with no model involved | the spec | `tool`, `operation`, `next` |
| `human` | approval by a person | a person | `approvers`, `approved`, and a `timeout` with `next` |
| `handoff` | hand the case to a team or system and stop | the spec | `to` |
| `end` | stop: the workflow completed | the spec | nothing |

A human step routes on `approved`, `rejected` (optional; without it a rejection ends
the run) and `timeout.next`. Any step in a loop can set `max_visits`.

`parallel`, `join` and `subworkflow` are not step kinds yet.

### Data between steps

A step reads data with references: `{input.case_id}` reads one of the workflow's
declared `inputs`, and `{lookup.amount_minor}` reads an earlier step's output. They
work in a tool step's `args` and in an agent or decision step's `input`. A string
that is only a reference keeps the value's type, so `amount_minor:
"{lookup.amount_minor}"` passes an integer. A rule's `arg` uses the same path
without braces.

| step kind | what later steps can read |
|---|---|
| `agent` | `answer`, `outcome` |
| `decision` | `choice`, plus its declared `outputs` |
| `human` | `decision`, `by` |
| `rule` | `result` |
| `tool` | its declared `outputs`, or anything it returns if it declares none |

## What `validate` checks

| code | meaning |
|---|---|
| `PAC-080` | a step cannot be reached from `start` |
| `PAC-081` | a loop in which no step sets `max_visits` |
| `PAC-082` | a route to a step that does not exist, or a decision choice with no route |
| `PAC-083` | a step that moves money can be reached without passing the `approved` branch of a human step |
| `PAC-084` | a human step with no timeout, or no step to escalate to |
| `PAC-085` | a step reads an output that no step before it, on every path, produces |
| `PAC-086` | the workflow's budget is smaller than its agents' own budgets need on the cheapest route to an end (warning) |
| `PAC-087` | a branch that no scenario's `expect.path` takes (warning) |
| `PAC-088` | a malformed step: a duplicate id, an unknown kind, or a missing field its kind needs |
| `PAC-089` | a workflow scenario that does not fit its workflow: its path, decisions, approvals, input or fixtures |

An agent, tool or operation in a step that does not resolve is `PAC-020`, as it is
anywhere else.

**PAC-083 is the check that matters most.** It walks every route from `start` that
does not pass an approval, and fails if any of them reaches a money step. A money
step is either:

- a `tool` step whose operation has `side_effects: money`; or
- an `agent` step whose agent may run a money operation that an `allow` policy
  covers and no `require_approval` or `deny` policy does.

A rejection or a timeout is not an approval. This extends PAC-074 from one agent to
every path through a workflow.

## Scenarios

A scenario names either an `agent` or a `workflow`, never both. A workflow scenario
gives the workflow's `input` as a mapping, provides tool `fixtures` as an agent
scenario does, and scripts the steps a model or a person would decide:

```yaml
workflow: WF-payment-exception
input: {case_id: "88121"}
fixtures:
  TOOL-case-management.get_case: {case_id: "88121", end_to_end_id: E2E-77F, status: RJCT, reason: AC04}
  ...
decisions: {classify: {choice: repair, field: creditor.account, new_value: "DE89370400440532013000"}}
approvals: {approve-repair: approved}
expect:
  path: [open-case, investigate, classify:repair, lookup, size:else, approve-repair:approved, apply-repair, done]
  must_call: [TOOL-case-management.propose_repair]
  outcome: completed
```

A path lists every step taken. A step that branches is written with the branch it
took: `classify:repair`, `size:else`, `approve-repair:timeout`. `validate` checks
each path against the graph without running it (PAC-089), and warns about any
branch no scenario takes (PAC-087).

`keelspec simulate` walks the workflow. Agent steps run through the real agent loop,
with the scripted model and the fixtures, exactly as agent scenarios do. Tool steps
answer from fixtures, rules evaluate, and decisions and approvals come from the
script. A decision outside the declared choices stops the run, because the workflow
checks the model's choice rather than trusting it. The outcome is `completed` (an
`end` step), `handed_off`, `rejected`, `timeout`, or `stopped:<step>:<why>`.

```bash
keelspec simulate WF-payment-exception
```

## Running a workflow

```bash
pip install 'keelspec[runtime]'
keelspec run WF-payment-exception '{"case_id": "88121"}'
keelspec approvals list
keelspec approvals approve <run> <step> --by <name>     # or: reject
keelspec run --resume <run>
```

The runner follows the same routes as `simulate`, with real parts:

- `agent` steps are governed agent runs, with the same policies, budgets,
  approvals and records as `keelspec run AGENT-x`. If the agent pauses for an
  approval, the workflow pauses with it, and resuming the workflow resumes the agent.
- `decision` steps ask the model to choose one of the declared choices and fill the
  declared outputs, with no tools offered. A reply outside the choices stops the run
  (`stopped:<step>:invalid_choice`), and a router refusal is never retried.
- `tool` steps call the real tool server.
- `human` steps write an approval request and pause. A person approves or rejects
  it. If nobody has decided when the run is resumed and the timeout has passed, the
  run takes the timeout route.

Before anything runs, every tool server the workflow can reach is opened and
checked against its `TOOL-` file (PAC-073), and the bundle must pass validation
(PAC-079).

State lives in `.keelspec/workflows/<run_id>/`. `run.json` is the record: step ids,
kinds, branches, outcomes, and the ids of the agent runs inside the workflow. It
holds no content. `state.json` holds what later steps need to read, such as tool
results and the model's choice, so the run can resume. It is deleted when the run
ends.

## The example

`examples/payments-exceptions/product/workflows/WF-payment-exception.md` handles one
exception case end to end. It has ten steps and eight branches, and six scenarios
take every branch. `apply-repair` is the only step that moves money, and the only
route to it is the `approved` branch of `approve-repair`. Route `classify: repair`
straight to it and `validate` fails:

```
PAC-083 product/workflows/WF-payment-exception.md: WF-payment-exception: step
'apply-repair' calls TOOL-case-management.propose_repair, and is reachable with no
approval: open-case -> investigate -> classify -> apply-repair
```

## Not yet

- **`parallel`, `join` and `subworkflow` steps.**
- **A scheduler for timeouts.** Today a timeout is noticed when the run is resumed;
  nothing wakes a paused run on its own.
- **A durable-engine adapter** (Temporal, for example), when a deployment needs
  timers that last days or needs scale. The spec stays independent of the engine.

These are out of scope: a visual builder (the markdown is the source of truth),
agents messaging each other outside declared steps, and workflows written by a model
at run time. `keelspec orchestrate` can propose a new `WF-` as a pull request, and a
person merges it.
