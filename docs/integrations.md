# Integrations, MCP and secrets

## KeelSpec uses MCP in two directions

- **As a server.** `keelspec mcp` serves the spec to an AI assistant. It covers the
  graph, agent cards, policy decisions for hypothetical calls, and the agent
  inventory. It also serves what has happened: run records, pending approvals and
  evidence. Every tool is read-only, and there is no approve tool.
- **As a client.** `keelspec run` connects an agent to the tool servers its `TOOL-`
  files declare, over stdio or HTTP. It offers the model only the operations the
  file allows, and decides every call by policy before it runs.
  `keelspec tools check` catches a server whose operations have drifted from its
  file (PAC-073).
- **As a gateway.** `keelspec gateway AGENT-x` is an MCP server that sits between an
  agent built in any framework and its tool servers, and decides every call by the
  agent's policies. See [the policy gateway](gateway.md).

## Drafting a `TOOL-` file from what exists

Writing a `TOOL-` file by hand is slow when the server or the API already exists.
`keelspec tools import` writes a draft for a person to finish:

```bash
keelspec tools import TOOL-orders --mcp -- python -m orders_server   # a stdio server
keelspec tools import TOOL-orders --url https://orders.internal/mcp  # over HTTP
keelspec tools import TOOL-disputes --openapi api/disputes.yaml      # an OpenAPI 3 file
```

Put flags before `--`: everything after it is the server's command.

The draft is unfinished on purpose:

- Only operations the source marks read-only (an MCP `readOnlyHint`, or an OpenAPI
  `GET`, `HEAD` or `OPTIONS`) get `side_effects: read`. Everything else is `write`, and
  nothing is ever `money`. Mark it yourself.
- No policy is written. With no matching policy every call is denied, so the tool can
  be reviewed in the repository while no agent can use it.
- Properties whose names suggest personal data (name, email, phone, address, account,
  card) are listed in a comment at the top, for you to tag under `fields`.
- `data_classes` is `[internal]` until you set it.
- Descriptions are copied from the source. No model is called, and the same source
  always gives the same file.

An OpenAPI file describes the operations but not the MCP server that will serve them,
so its draft has `server: {todo: ...}`. PAC-097 flags that: a warning while no agent
uses the tool, an error once one does, so a draft can be merged for review but never
run. KeelSpec does not translate MCP calls into HTTP; something still has to serve
them as MCP.

The import never overwrites a file. Later, `--check` compares the source with the
digests the import recorded (the `imported` block, which you leave as it is) and lists
operations added, removed or changed at the source. It exits 1 if anything changed,
so it can run in CI. Your own edits to descriptions or side effects do not count as
changes.

## Workday, Jira, Salesforce and other systems

Connect them through MCP servers rather than KeelSpec plugins. Use the vendor's own
server where one exists. Atlassian publishes one for Jira and Confluence. Check what
a vendor offers before you rely on it.

KeelSpec's part is to write a `TOOL-` file for each system. The file allowlists
the operations an agent may use, with their side effects (none, read, write or
money) and their data classes. The agent's policies then decide each call.

Building a KeelSpec connector per system would duplicate the vendors' servers and
need maintaining forever.

Two plugins are worth building:

- **`keelspec tools import`** (planned). It drafts `TOOL-` files from an MCP server's
  tool list or an OpenAPI spec, so connecting a new system takes minutes.
- **`keelspec intake`** (exists) brings GitHub issues, Jira tickets and Linear issues in as feature
  specs. It runs
  the other way, from tickets to specs.

## Secrets: KeelSpec stores none

- **The model key.** `keelspec.runtime.yaml` names the environment variable that
  holds it (`api_key_env`), never the key itself.
- **Tool credentials.** Each tool server reads its own credentials from its own
  environment, or from your secret manager (Vault, a cloud secret manager, and so
  on). A server reached over HTTP authenticates itself.
- **The repository.** It never holds a secret, and `scripts/check_no_secrets.py`
  enforces that in CI.

This is deliberate. A bank reviewing KeelSpec has no credential handling to audit,
and the claim holds because there is no code that could break it.

## NoCodeAPI

NoCodeAPI already holds third-party credentials: a user creates an endpoint, and
NoCodeAPI encrypts and stores the key. That makes it a natural credential hub for
KeelSpec agents. Build the integration as follows:

- **The credentials stay in NoCodeAPI.** KeelSpec never sees them.
- **One narrow `TOOL-` file per connector.** For example, `TOOL-hubspot` declares
  `get_contact` as read and `update_deal` as write. A single server with every
  connector behind it would make the allowlist meaningless.
- **An MCP server in front of NoCodeAPI.** It is shipped as `keelspec-nocodeapi`, or
  as part of NoCodeAPI itself, not in KeelSpec's core, so the core's no-credentials
  claim stays true.
- **Endpoint URLs are secrets.** A NoCodeAPI endpoint URL carries an access token in
  its path (`https://v1.nocodeapi.com/<user>/<service>/<token>/...`) and is meant to
  be callable from client-side code. Anyone with the URL can use it. So the URL
  goes in the MCP server's environment or secret store, keyed by name, and never in
  a `TOOL-` file or the repository.
- **An optional extra.** If NoCodeAPI adds an optional per-endpoint header key or an
  IP allowlist, a leaked URL alone would no longer be enough to call it. That is
  worth considering for agent use.
