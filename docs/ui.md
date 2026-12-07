# `keelspec ui`

A local web page over the spec and what has happened, for the people who do not use
the command line: the payments ops lead who approves, and the risk or audit team who
asks what the agents may do.

```bash
keelspec ui                    # http://127.0.0.1:8765
keelspec ui --port 9000 --open
keelspec ui --host 0.0.0.0     # a shared, read-only view on a trusted network
```

## What it shows

| page | what is on it |
|---|---|
| Overview | what the gate says now (the same check as CI), approvals waiting, runs, agents |
| Approvals | every pending request: run, agent or workflow, step, operation, the policies that asked for a person, who may approve. Approve or Reject, signed with your name. Recently decided requests below. |
| Line | the ledger `keelspec line` keeps, and every orchestrator run: status, tier, who must approve it (AI approver or a person, with the reasons), change size, escalation rules hit, checks and kept artifacts |
| Workflows | each workflow as declared, step by step, with its routes. Steps that move money are marked red, with the reason. |
| Runs | every workflow run and agent run on this machine, newest first. A workflow run shows its route on the diagram, its steps, and each agent run inside it with every policy decision. |
| Inventory | the agent inventory, the same rows as `keelspec inventory` |
| Evidence | the records in `.keelspec/evidence`, with Verify, which recomputes every digest against the tree as it is now |

## What it changes, and what it does not

- **One thing: an approval decision.** Approve and Reject call the same code as
  `keelspec approvals approve|reject`, and the name you type goes on the record.
- **It does not resume the run.** It holds no model key and starts no tool server.
  After a decision it shows the command to resume (`keelspec run --resume <run>`),
  which whoever runs agents uses.
- **It never edits a spec.** Rules change through the repository and a pull
  request, so they are reviewed and the history stays. A page that could edit them
  would sidestep the review it exists to support.

## Security

- **Local by default.** It binds to 127.0.0.1. On any other address the page is
  read-only and Approve and Reject are refused, because KeelSpec has no login: anyone
  who could load the page could sign.
- **A token per start.** Every API request carries a random token printed into the
  page, so another web page in your browser cannot call it.
- **The Host header must name the address it serves**, which stops DNS rebinding.
- **A strict Content Security Policy**: scripts and styles from the page itself only,
  no framing.
- **Nothing to install.** It uses Python's standard library, so the core install
  (pyyaml and pydantic) is still all KeelSpec needs (I-4).

## Not yet

- The arguments of a call waiting for approval are not shown, because run records
  hold no content (I-8). Check the case in your own system before you sign. A
  redacted summary attached to the approval request is a possible next step.
- Sign-in, roles and a hosted, multi-user version. For now, approvers on a shared
  machine identify themselves by name, as with the CLI.
