# The playground: KeelSpec running live on keelspec.com

Status: built 2026-12-03. Live runs switch on when the owner puts a FifeRouter key in
the server's `.env` (see "Going live"); until then Validate and Simulate work and Run says
it is not switched on yet.

The code: `site/playground/` (the service, `play.py`, and `worker.py`, one process per
action), the gate and forwarding in `site/api/app.py`, the page in
`site/tools/playground_page.py` and `site/public/playground.js`, and the tests in
`tests/test_playground.py`.

## What a visitor does

1. Leaves an email address (the gate; it also records the lead).
2. Opens the payments example: the workflow, the agent, its policies and scenarios.
3. Edits a policy, an agent's instructions or a workflow step in the browser.
4. Clicks **Validate** and sees the PAC codes, or **Simulate** and sees every
   scenario's route.
5. Clicks **Run** with a case id. The workflow runs for real: the three example MCP
   servers (synthetic data), a real model through FifeRouter, every tool call decided
   by policy. The run view shows each step, each policy decision and the route.
6. At the approval step the run pauses. The visitor plays the payments ops lead and
   clicks **Approve** or **Reject**, and the run continues.
7. Sees the run record, the agent inventory and an evidence record for what they ran.

## Decisions

| question | decision |
|---|---|
| model endpoint | FifeRouter, a low-cost model |
| spending | hard cap of USD 5 a day, set on the FifeRouter key itself, so a 402 `spend_cap` refusal stops runs even if every other limit fails |
| access | Validate, Simulate, the inventory and evidence are open. Run asks for an email first; the address goes to the site's existing lead store with source `playground` |
| per visitor | 2 runs a day, 1 at a time |
| per run | agent budgets clamped to 20 steps, USD 0.50 and 90 s whatever the visitor's file says; at most 4 agent steps; `max_visits` clamped to 3; the worker is killed at 150 s |
| data | synthetic only; content capture off; run directories deleted after 24 hours |

## Architecture

```
browser ── /playground.html (static, same site chrome)
   │
   └── /api/play/*  ── edge (Caddy) ──> keelspec-api ── private network ──> keelspec-playground
                                          │  one temp copy of the example per session
                                          │  keelspec validate / simulate / run WF-x
                                          ├── stdio ──> servers.case_management
                                          ├── stdio ──> servers.payments_ledger
                                          ├── stdio ──> servers.iso20022_parser
                                          └── HTTPS ──> FifeRouter (its own key)
```

- **A separate container**, `keelspec-playground`, beside the site API in
  `site/docker-compose.yml`. It gets its own FifeRouter key and nothing else: no
  admin token, no session secret, no lead store, and no Postmark or Anthropic keys.
  CPU, memory and process limits keep it from starving the site, which shares the
  same Hetzner box, and it runs with no Linux capabilities.
- **Only the site API reaches it.** The edge already sends `/api/*` to the site API,
  so no edge configuration changed. The API holds the email gate: it signs a
  `play_email` cookie, and forwards only the playground's own `play_sid` cookie plus
  hashes of the email and IP. The playground never sees an address.
- **One process per action.** Validate, simulate and runs each start `worker.py` in
  the session's directory with a time limit, and with an environment that holds the
  model key only for runs.
- **Sessions are directories.** Each session is a temporary copy of
  `examples/payments-exceptions/` plus a signed cookie. Edits are written into the
  copy; nothing a visitor does touches another session or the image.

## What a visitor may edit, and why not more

A `TOOL-` file's `server.command` is a program the runtime starts. Letting a visitor
edit tool files, the config, or the server code would let them run any command on the
server. So the playground accepts edits to these files only:

- `product/policies/*.md`
- `product/agents/*.md`, with `tools` restricted to the three example tools
- `product/workflows/*.md`
- `product/scenarios/*.md`

The playground also refuses edits that are not valid YAML frontmatter or are over
32 KB. It never loads plugins (`-p`), and it never accepts a new `TOOL-` file or a
change to `product.config.yaml`. The example's tool files and servers are baked into
the image, read-only.

## The factory tab

`playground.html#factory` runs the factory demo (`examples/factory-demo/factory_demo.py`)
with the visitor's settings: each feature's risk, whether the low-risk tier allows AI
approval, `max_diff_lines`, the escalation paths, whether the approver says yes, whether
the copy fix also bumps a dependency, and whether someone pushes to the approved branch
afterwards. The page shows who approves each change and why, merge-check before and
after the extra commit, the ledger, the config the settings wrote, kaizen, and every
command with its output.

- **Values, never commands.** `factory_demo.check()` refuses unknown keys and
  malformed values, and `config_text()` writes the config itself. Escalation paths are
  limited to letters, digits, `. _ - / *`, with no `..`. The checks it runs are fixed.
- **No model, no key, no email.** The builder, critics and approver are scripted; the
  route is decided by the real change review, eligibility rules and merge-check, over a
  real git repository in a temporary directory that is deleted afterwards.
- **Limits.** `POST /api/play/factory` runs one worker process with a 55-second limit
  (the API proxy waits 60), at most 2 at once (`PLAYGROUND_FACTORY_LIVE`), and 30 runs
  per IP per day (`PLAYGROUND_FACTORY_PER_DAY`). It needs no session.
- **The image needs git**, installed from Debian's packages in the Dockerfile, and
  the deploy job copies `factory_demo.py` into it.

## API

| method | path | does |
|---|---|---|
| POST | `/api/play/session` | email in, session cookie and a fresh copy out |
| GET | `/api/play/files` | the editable files |
| PUT | `/api/play/files/{path}` | save one edit (allowlisted paths only) |
| POST | `/api/play/validate` | `keelspec validate --json` |
| POST | `/api/play/simulate` | every scenario, with routes |
| POST | `/api/play/run` | start `WF-payment-exception` with `{case_id}`; returns a run id |
| GET | `/api/play/runs/{id}` | the record so far (polled by the page) |
| POST | `/api/play/runs/{id}/approve` and `/reject` | sign as the visitor, then resume |
| GET | `/api/play/inventory` | `keelspec inventory --format json` |
| POST | `/api/play/factory` | the factory line with `{settings}`; no session needed |

## Build order (all done, 2026-12-03)

1. **Workflow runner.** Done: `keelspec run WF-x`, approve or reject, resume.
2. **Playground service.** Sessions, the edit allowlist, the endpoints above, rate
   limits, the 24-hour cleanup, and tests that try to escape the allowlist.
3. **The page.** Editor, run view (polling), approval buttons, inventory and evidence.
4. **Going live.** These steps need the owner:
   - Create a FifeRouter key with a USD 5 daily cap.
   - Put it in `/opt/keelspec-site/.env` as `PLAYGROUND_FIFEROUTER_API_KEY`. It never
     goes in the repository or the chat.
   - Pick the model.
   - Merge, which deploys.

## Risks

- **Cost.** The FifeRouter cap is the backstop; the per-visitor limits keep normal
  use far below it.
- **Abuse.** Rate limits per session and per IP (salted hash, as the site already
  does). The email gate raises the effort.
- **Prompt injection by visitors.** This is the point of the demo: a visitor who
  writes "release the funds" into an agent's instructions should see the policy
  refuse it. Funds cannot actually move, because the servers are synthetic.
- **Load on a small server.** One run at a time per visitor and a global
  concurrency limit (4). If it is popular, the box goes up a size.
