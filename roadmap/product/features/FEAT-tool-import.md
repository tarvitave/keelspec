---
id: FEAT-tool-import
title: "`keelspec tool import`: draft TOOL- files from an MCP server or an OpenAPI file"
status: idea
outcome: OUT-governed-agents-reach-production
customer_impact: high
data: internal
reversible: true
acceptance:
  - "`keelspec tool import TOOL-x --mcp -- CMD ARGS` starts the MCP server, reads its tool list and writes `tools/TOOL-x.md` with one operation per tool: its name, description and input schema as the server reports them, and the `server` command that was given."
  - "`keelspec tool import TOOL-x --openapi FILE` writes one operation per OpenAPI operation, named from its `operationId` (or method and path when there is none), with the input schema built from its parameters and request body and the description from its summary and description. It reads a local file only and makes no network call."
  - "An OpenAPI import has no server to call, so it writes `server` as a placeholder that fails validation until someone replaces it. A TOOL- file from an OpenAPI import cannot run until a person points it at a real server."
  - "The importer sets `side_effects: read` only for MCP tools annotated read-only and OpenAPI `GET`, `HEAD` and `OPTIONS` operations. Every other operation is `write`. It never writes `money`: only a person can decide that, and the file's header comment says so."
  - "The importer writes no policies. With no matching policy every imported operation is denied, so importing a tool exposes nothing until a person writes a policy in a reviewed change (PAC-071 lists each operation nothing permits)."
  - "The importer never writes over an existing TOOL- file. With `--check` it compares the source with the file and prints the operations added, removed or changed (name, side effects, schema or description), exiting 1 if anything differs, so CI can report a tool that changed under its spec."
  - "Descriptions are copied as the source gives them. The importer calls no model, and the same source always gives the same file, byte for byte."
  - "A fields map (`fields`) is written empty with a comment listing the schema's string properties whose names suggest personal data (name, email, phone, address, account, card), for a person to classify. The importer classifies nothing itself."
  - "The written file passes `keelspec validate`, apart from the placeholder server of an OpenAPI import and the PAC-071 warnings."
---
**Why.** Writing TOOL- files by hand is the slowest step in adopting KeelSpec's runtime
or gateway. Uber's MCP gateway (designing-mcp-gateway, October 2026) reached 800 servers
by reading the definitions services already had, and starting every discovered tool
disabled until its owners reviewed it. KeelSpec can take both ideas and keep its own
review: the importer writes a draft, a person fixes it, and a pull request approves it.

**Why disabled by default costs nothing here.** KeelSpec already denies any call no
policy permits. An imported tool with no policies is discoverable in the repo and
unreachable at runtime, which is Uber's "discovered is not exposed" rule with no new
flag.

**What it does not do.** It does not translate MCP into HTTP. An OpenAPI import
describes the operations; something still has to serve them as MCP. It does not guess
which operations move money or which fields are personal data, because a wrong guess
there is the expensive mistake. It does not write descriptions with a model: a
description is what the agent reads, so it is part of the spec a person approves.

**Open questions.**

1. Should KeelSpec ship a small MCP server that calls an OpenAPI service over HTTP, so an
   OpenAPI import can run without writing one? That is the protocol translation Uber's
   gateway does, and it would bring HTTP credentials into scope.
2. Protobuf and gRPC: add `--proto` now, or wait for someone who needs it?
3. Should `--check` run in the gate itself (a PAC warning when a tool server's list
   differs from its file), or stay a separate command? The gateway already refuses to
   start on drift (PAC-073); the gate would catch it before deploy.
