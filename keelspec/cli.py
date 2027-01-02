"""The ``keelspec`` command line: build | validate.

    keelspec build                       # regenerate the JSON bundle
    keelspec validate                    # schema + graph + staleness (CI gate)
    keelspec validate --watch            # the same gate, on every save
    keelspec evidence -o build/ev.json   # content-addressed audit record
    keelspec runs                        # what the agent-built line has been doing
    keelspec simulate                    # replay agent and workflow scenarios offline
    keelspec eval AGENT-x --runs 5       # the same scenarios against the real model
    keelspec inventory                   # the agent inventory, derived from the spec
    keelspec tools check                 # MCP servers vs their TOOL- artifacts (PAC-073)
    keelspec tools import TOOL-x --mcp -- python -m srv   # draft a TOOL- file (or --openapi)
    keelspec lsp                         # language server, on stdio
    keelspec mcp                         # the graph as tools, for an agent
    keelspec -c product.config.yaml -p product_hooks.py validate

Exit code is non-zero iff validation found errors — wire ``keelspec validate`` into CI.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import pathlib
import sys

from . import engine, evidence, metrics, orchestration, risk
from .config import load_config
from .plugin import load_plugin, plugin_relpath, resolve_plugin


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="keelspec", description="Product-as-code as a validated graph.")
    p.add_argument("-c", "--config", default="product.config.yaml", help="path to product.config.yaml")
    p.add_argument("-C", "--root", default=".", help="project root (paths are resolved from here)")
    p.add_argument("-p", "--plugin", default=None, help="project plugin module or .py file")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build", help="regenerate the committed JSON bundle(s)")
    val = sub.add_parser("validate", help="schema + graph + staleness checks (CI gate)")
    val.add_argument("--json", action="store_true", dest="as_json",
                     help="emit findings as JSON — codes are an API, so make them parseable")
    val.add_argument("--watch", action="store_true",
                     help="re-validate on every change until interrupted (not a gate)")
    ev = sub.add_parser(
        "evidence",
        help="emit a content-addressed record of what was checked, when, and on what",
    )
    ev.add_argument("-o", "--output", default=None,
                    help="write the record here instead of stdout")
    ev.add_argument("--verify", metavar="RECORD", default=None,
                    help="recompute the digests in an existing record instead of making one")

    lsp_p = sub.add_parser("lsp", help="run the language server on stdio (needs keelspec[lsp])")
    # Many clients (vscode-languageclient, Neovim configs) pass --stdio. It is the only
    # transport, so accept the flag rather than fail at start-up.
    lsp_p.add_argument("--stdio", action="store_true", help="accepted for clients that pass it; stdio is the only transport")
    sub.add_parser("mcp", help="serve the product graph over MCP on stdio (needs keelspec[mcp])")
    ui = sub.add_parser("ui", help="a local web page: approvals inbox, workflow diagrams, "
                                   "runs, inventory and evidence")
    ui.add_argument("--host", default="127.0.0.1",
                    help="address to serve on (default 127.0.0.1; any other is read-only)")
    ui.add_argument("--port", type=int, default=8765)
    ui.add_argument("--open", action="store_true", dest="open_browser",
                    help="open it in the default browser")

    orc = sub.add_parser(
        "orchestrate",
        help="run the agent-built lifecycle over one artifact (ST-01..ST-06)",
    )
    orc.add_argument("feature", help="the artifact id to build, e.g. FEAT-refunds")
    orc.add_argument("--dry-run", action="store_true",
                     help="use the offline stub runner: exercises the pipeline, calls no model")
    orc.add_argument("--resolve", action="append", default=[], metavar="ID=ANSWER",
                     help="answer a Disambiguate question (repeatable)")
    orc.add_argument("--approve", action="append", default=[], metavar="ROLE=NAME",
                     help="accept the spec at the human gate in a role (repeatable)")
    orc.add_argument("--max-repair", type=int, default=None,
                     help=f"bounded repair rounds (default {orchestration.Orchestrator.MAX_REPAIR})")
    orc.add_argument("--write", action="store_true",
                     help="let the Develop station actually edit files (default: propose only)")
    orc.add_argument("--builder", choices=["keelspec", "claude-code", "codex", "devin", "copilot"],
                     default="keelspec",
                     help="who runs ST-04 Develop: the built-in station (default), an "
                          "external agent's CLI in an isolated git worktree (claude-code, "
                          "codex), or a remote agent whose pull request is fetched and "
                          "measured (devin, copilot)")
    orc.add_argument("--isolate", action="store_true",
                     help="run the built-in builder in a throwaway git worktree too, so "
                          "its change is measured from git (needed for AI approval)")
    orc.add_argument("--branch", action="store_true",
                     help="commit a proposed change and its run record to a new branch "
                          "keelspec/<id> (no checkout; your tree is untouched)")
    orc.add_argument("--no-clean", action="store_true",
                     help="skip ST-04b Clean (one fewer model call per run)")
    orc.add_argument("--cross-provider", action="store_true",
                     help="add a non-Claude critic via OpenRouter (needs OPENROUTER_API_KEY)")
    orc.add_argument("-o", "--output", default=None,
                     help="write the run report here instead of stdout")

    ln = sub.add_parser(
        "line",
        help="run several features down the line at once, each in its own worktree, "
             "with a ledger; with no ids, show the ledger")
    ln.add_argument("features", nargs="*", help="feature ids to run")
    ln.add_argument("--status", default=None, metavar="VALUE",
                    help="also run every feature whose status is VALUE, e.g. ready")
    ln.add_argument("--parallel", type=int, default=2,
                    help="features in flight at once (default 2)")
    ln.add_argument("--builder", choices=["keelspec", "claude-code", "codex", "devin", "copilot"],
                    default="keelspec", help="who runs ST-04 Develop (default: built-in)")
    ln.add_argument("--branch", action="store_true",
                    help="put each proposed change on a branch keelspec/<id>")
    ln.add_argument("--cross-provider", action="store_true",
                    help="add a non-Claude critic via OpenRouter (needs OPENROUTER_API_KEY)")
    ln.add_argument("--dry-run", action="store_true",
                    help="use the offline stub runner: calls no model")
    ln.add_argument("--reviewed", default=None, metavar="ID",
                    help="mark a proposal as reviewed by a person (frees review capacity)")
    ln.add_argument("--by", default="", help="with --reviewed: who reviewed it")
    ln.add_argument("--json", action="store_true", dest="as_json", help="print the ledger as JSON")

    mc = sub.add_parser(
        "merge-check",
        help="exit 0 if the pull request at HEAD is an AI-approved, low-risk change that "
             "may merge without a person's review")
    mc.add_argument("--base", default="origin/main",
                    help="the branch the pull request targets (default origin/main)")
    mc.add_argument("--run", default=None, metavar="RUN_ID",
                    help="the run to check (default: the KeelSpec-Run: trailer)")
    mc.add_argument("--json", action="store_true", dest="as_json")

    sl = sub.add_parser(
        "slop", help="count slop signals in the change: duplication, hidden failures, "
                     "hollow or deleted tests (warns; exit 1 only for a blocked signal)")
    sl.add_argument("--base", default=None,
                    help="measure HEAD against its merge base with this branch, as in CI "
                         "(default: the working tree against HEAD)")
    sl.add_argument("--feature", default=None, metavar="ID",
                    help="apply this feature's risk tier: its slop.block and slop.ignore")
    sl.add_argument("--tier", default=None, metavar="NAME",
                    help="apply this tier's slop.block and slop.ignore by name, for a "
                         "change with no feature (a CI gate on every pull request)")
    sl.add_argument("--json", action="store_true", dest="as_json")

    kz = sub.add_parser(
        "kaizen", help="write .keelspec/kaizen.md: what the line keeps getting wrong, "
                       "and where to change it")
    kz.add_argument("--last", type=int, default=50, help="runs to read (default 50)")

    ink = sub.add_parser(
        "intake",
        help="import a ticket as a draft feature, or sync imported features with their tickets",
    )
    ink.add_argument("ticket", nargs="?", default=None,
                     help="a GitHub issue URL, owner/repo#N, a Jira or Linear URL, a Jira or "
                          "Linear key, or linear:KEY / jira:KEY when both are configured")
    ink.add_argument("--id", default=None, dest="feature_id",
                     help="the feature id to create (default: derived from the ticket key)")
    ink.add_argument("--sync", action="store_true",
                     help="check every imported feature against its ticket and show the changes")
    ink.add_argument("--apply", action="store_true",
                     help="with --sync, write the changes (refused on the default branch)")

    pol = sub.add_parser("policy", help="the governed-agent policy engine")
    pol_sub = pol.add_subparsers(dest="policy_cmd", required=True)
    exp = pol_sub.add_parser(
        "explain", help="decide a hypothetical tool call without executing anything")
    exp.add_argument("agent", help="the agent id, e.g. AGENT-payment-exceptions")
    exp.add_argument("tool", help="the tool id, e.g. TOOL-case-management")
    exp.add_argument("operation", help="the tool operation, e.g. release_funds")
    exp.add_argument("args", nargs="?", default="{}",
                     help="the call's arguments as JSON (default: {})")

    run = sub.add_parser("run", help="run a governed agent or workflow (needs keelspec[runtime])")
    run.add_argument("agent", nargs="?", default=None,
                     help="the agent (AGENT-x) or workflow (WF-x) id")
    run.add_argument("input", nargs="?", default=None,
                     help="the input text for an agent; a JSON object of inputs for a workflow")
    run.add_argument("--resume", default=None, metavar="RUN_ID",
                     help="continue a run paused for approval, once it is decided")
    run.add_argument("--fixtures", default=None, metavar="SCN_ID",
                     help="answer tool calls from this scenario's fixtures (offline)")
    run.add_argument("--capture-content", action="store_true",
                     help="also write prompts, completions and tool data to content.jsonl")
    run.add_argument("--router-explain", action="store_true",
                     help="print the router's plan for the first step before running")
    run.add_argument("--runtime-config", default="keelspec.runtime.yaml",
                     help="router and telemetry settings (default: keelspec.runtime.yaml)")

    tl = sub.add_parser("tools", help="check MCP servers against their TOOL- artifacts, "
                                      "scaffold a server, or import a draft TOOL- file")
    tl.add_argument("action", choices=["check", "scaffold", "import"])
    tl.add_argument("tool_ids", nargs="*", metavar="TOOL_ID",
                    help="check: these tools (default: all); scaffold and import: exactly "
                         "one (import --mcp: then `--` and the server's command)")
    tl.add_argument("--mcp", action="store_true",
                    help="import: from an MCP server started by the command after `--`")
    tl.add_argument("--url", help="import: from an MCP server over streamable HTTP")
    tl.add_argument("--openapi", metavar="FILE", help="import: from a local OpenAPI 3 file")
    tl.add_argument("--title", help="import: the artifact's title (default: from the source)")
    tl.add_argument("--check", action="store_true", dest="import_check",
                    help="import: compare the source with the existing file and list what "
                         "changed there since it was imported; exit 1 if anything did")
    tl.add_argument("--out", default="servers",
                    help="scaffold: directory the server package goes under (default: servers)")
    tl.add_argument("--force", action="store_true", help="scaffold: overwrite existing files")
    tl.add_argument("--json", action="store_true", dest="as_json",
                    help="check: emit findings as JSON")

    sim = sub.add_parser("simulate", help="replay scenarios offline with a scripted model")
    sim.add_argument("target", nargs="?", default=None,
                     help="an agent (AGENT-x), a workflow (WF-z) or one scenario (SCN-y); "
                          "default: every scenario")

    evl = sub.add_parser("eval", help="run scenarios against the real model, several times, "
                                      "and report how often they pass")
    evl.add_argument("target", nargs="?", default=None,
                     help="an agent (AGENT-x), a workflow (WF-z) or one scenario (SCN-y); "
                          "default: every scenario")
    evl.add_argument("--runs", type=int, default=5, help="runs per scenario (default: 5)")
    evl.add_argument("--max-cost-usd", type=float, default=None, metavar="USD",
                     help="stop when the recorded cost reaches this (needs prices for the model)")
    evl.add_argument("--baseline", default=None, metavar="PATH",
                     help="an earlier result: list the scenarios whose pass rate fell")
    evl.add_argument("--out", default=None, metavar="PATH",
                     help="where to write the result (default: .keelspec/evals/eval-<time>.json)")
    evl.add_argument("--runtime-config", default="keelspec.runtime.yaml",
                     help="router and eval settings (default: keelspec.runtime.yaml)")

    inv = sub.add_parser("inventory", help="the agent inventory: owners, risk tiers, money "
                                           "operations and their guards, scenarios")
    inv.add_argument("--format", choices=["md", "csv", "json"], default="md")
    inv.add_argument("-o", "--output", default=None, help="write here instead of stdout")
    sim.add_argument("--junit", default=None, metavar="PATH", help="also write JUnit XML here")
    sim.add_argument("--evidence", nargs="?", const="", default=None, metavar="PATH",
                     help="also write an evidence record with the results (default: "
                          ".keelspec/evidence/simulation-<time>.json)")

    srv = sub.add_parser("serve", help="serve governed agents over HTTP, or as MCP tools "
                                       "(needs keelspec[runtime])")
    srv.add_argument("--host", default="127.0.0.1", help="interface (default: 127.0.0.1)")
    srv.add_argument("--port", type=int, default=8080, help="port (default: 8080)")
    srv.add_argument("--mcp", action="store_true",
                     help="serve each deployed agent as an MCP tool on stdio instead")
    srv.add_argument("--any-status", action="store_true",
                     help="serve agents that are not status: deployed (demos only)")
    srv.add_argument("--fixtures", default=None, metavar="SCN_ID",
                     help="answer tool calls from this scenario's fixtures (offline demo)")
    srv.add_argument("--runtime-config", default="keelspec.runtime.yaml",
                     help="router and telemetry settings (default: keelspec.runtime.yaml)")

    gw = sub.add_parser("gateway", help="an MCP server that puts one agent's policies in "
                                        "front of its tools, for an agent built in any "
                                        "framework (needs keelspec[runtime])")
    gw.add_argument("agent", help="the AGENT- whose policies apply, fixed for the process")
    gw.add_argument("--http", action="store_true",
                    help="serve streamable HTTP at /mcp instead of stdio")
    gw.add_argument("--host", default="127.0.0.1", help="with --http (default: 127.0.0.1)")
    gw.add_argument("--port", type=int, default=8090, help="with --http (default: 8090)")
    gw.add_argument("--approval-ttl", type=int, default=3600, metavar="SECONDS",
                    help="how long an approval stays usable (default: 3600)")
    gw.add_argument("--any-status", action="store_true",
                    help="serve an agent that is not status: deployed (demos only)")

    apr = sub.add_parser("approvals", help="list, show and sign approval requests")
    apr.add_argument("action", choices=["list", "show", "approve", "reject"])
    apr.add_argument("run_id", nargs="?", default=None)
    apr.add_argument("step", nargs="?", type=int, default=None)
    apr.add_argument("--by", default="", help="who approves (recorded in the file)")

    runs = sub.add_parser(
        "runs", help="add up the orchestrator runs, or list/show agent run records")
    runs.add_argument("action", nargs="?", choices=["list", "show"], default=None,
                      help="list agent run records, or show one (default: the line summary)")
    runs.add_argument("run_id", nargs="?", default=None)
    runs.add_argument("--json", action="store_true", dest="as_json",
                      help="emit the summary as JSON")
    runs.add_argument("--evidence", default=None, metavar="DIR",
                      help="kept evidence records, for the spec-drift rate "
                           "(default: .keelspec/evidence)")
    runs.add_argument("--days", type=int, default=30,
                      help="the window for the slop trends, in days back from the latest "
                           "run (default 30)")
    return p


def _pairs(values: list[str], flag: str, shape: str) -> dict[str, str] | None:
    out = {}
    for pair in values:
        key, _, value = pair.partition("=")
        if not key.strip() or not value.strip():
            print(f"{flag} expects {shape}, got: {pair}", file=sys.stderr)
            return None
        out[key.strip()] = value.strip()
    return out


def _brief(config, bundle: dict, feature: str) -> str:
    """The feature, what it points at, and what points at it -- then the rest by id.

    A brief of ids alone gives every station the names of the rules without their
    text, which is how a change ends up satisfying its criteria and breaking the
    rule next door.
    """
    def clean(rec: dict) -> dict:
        return {k: v for k, v in rec.items() if k != "_file" and v not in (None, "", [])}

    record = risk.find(bundle, feature)
    linked: list[dict] = []
    if record is not None:
        wanted: set[str] = set()
        for t in config.types:
            for ref in t.references:
                for rec in bundle.get(t.name, []):
                    raw = rec.get(ref.field)
                    vals = raw if isinstance(raw, list) else [raw] if raw else []
                    if rec.get("id") == feature:
                        wanted.update(str(v) for v in vals)
                    elif feature in vals:
                        wanted.add(rec.get("id"))
        linked = [clean(r) for recs in bundle.values() if isinstance(recs, list)
                  for r in recs if isinstance(r, dict) and r.get("id") in wanted]
    payload = {
        "artifact": clean(record) if record else None,
        "linked": linked,
        "graph": {name: [r.get("id") for r in recs]
                  for name, recs in bundle.items() if isinstance(recs, list)},
    }
    return json.dumps(payload, default=str)[:6000]


def _with_telemetry(handler, *args) -> int:
    """Export spans while a runtime command runs, when the OTEL_* environment asks
    for it, and flush them before exiting."""
    from .runtime.telemetry import configure_from_env
    configured = configure_from_env()
    try:
        return handler(*args)
    finally:
        if configured is not None:
            configured.shutdown()


def _run_agent(args, config, registry) -> int:
    from .runtime.bundle import BundleRefused, load_bundle
    from .runtime.fixtures import FixtureExecutor
    from .runtime.router_client import RuntimeSettings

    if bool(args.resume) == bool(args.agent):
        print("give an agent and input, or --resume RUN_ID", file=sys.stderr)
        return 2
    if args.agent and args.input is None:
        print("give the input text for the run", file=sys.stderr)
        return 2
    try:
        bundle, provenance = load_bundle(config, args.root, args.config, registry)
    except BundleRefused as exc:
        print(str(exc), file=sys.stderr)
        return 1
    settings = RuntimeSettings.load(pathlib.Path(args.root) / args.runtime_config)
    if settings.router.problem():
        print(settings.router.problem(), file=sys.stderr)
        return 2
    if args.capture_content:
        settings.capture_content = True
    if args.fixtures:
        try:
            executor = FixtureExecutor.from_scenario(bundle, args.fixtures)
        except KeyError as exc:
            print(str(exc).strip("'\""), file=sys.stderr)
            return 2
    else:
        try:
            import mcp  # noqa: F401  (fail early, with the install hint)

            from .runtime.mcp_client import MCPExecutor
        except ImportError:
            print("running against tool servers needs the runtime extra:\n\n"
                  "    pip install 'keelspec[runtime]'\n\nor run offline with "
                  "--fixtures SCN-id", file=sys.stderr)
            return 2
        executor = MCPExecutor(args.root)
    with contextlib.ExitStack() as stack:
        if hasattr(executor, "close"):
            stack.callback(executor.close)
        return _run_with(args, config, bundle, provenance, settings, executor)


def _run_with(args, config, bundle, provenance, settings, executor) -> int:
    from .runtime import approvals as _ap
    from .runtime.agent import ApprovalPending, resume_agent, run_agent, system_prompt
    from .runtime.fixtures import ToolError
    from .runtime.policy import AgentPolicies
    from .runtime.router_client import RouterClient, new_traceparent
    from .runtime.workflow import is_workflow_run
    if (args.agent or "").startswith("WF-") or \
            (args.resume and is_workflow_run(args.root, args.resume)):
        return _run_workflow(args, config, bundle, provenance, settings, executor)
    if args.agent and hasattr(executor, "open"):
        # Open every declared tool's session first: a drifted server refuses the run
        # before the model sees anything (PAC-073).
        try:
            ap = AgentPolicies.from_bundle(bundle, args.agent)
            for tool in ap.tools.values():
                executor.open(tool)
        except KeyError as exc:
            print(str(exc).strip("'\""), file=sys.stderr)
            return 1
        except ToolError as exc:
            print(str(exc), file=sys.stderr)
            return 1
    router = RouterClient(settings.router)
    kw = {"root": args.root, "router": router, "executor": executor, "settings": settings,
          "prices": config.prices}
    try:
        if args.resume:
            result = resume_agent(bundle, provenance, args.resume, **kw)
        else:
            if args.router_explain:
                from .runtime.agent import offered_tools
                ap = AgentPolicies.from_bundle(bundle, args.agent)
                plan = router.explain(
                    [{"role": "system", "content": system_prompt(bundle, ap.agent)},
                     {"role": "user", "content": args.input}], offered_tools(ap),
                    concept=ap.agent.get("concept") or "general.assist", session="explain",
                    critical=ap.agent.get("criticality") == "high",
                    traceparent=new_traceparent())
                print(json.dumps(plan, indent=2), file=sys.stderr)
            result = run_agent(bundle, provenance, args.agent, args.input, **kw)
    except (KeyError, ApprovalPending) as exc:
        print(str(exc).strip("'\""), file=sys.stderr)
        return 1
    rec = result.record
    print(f"── run {rec.run_id}: {rec.outcome} ({len(rec.steps)} step(s))", file=sys.stderr)
    if rec.outcome == "awaiting_approval":
        for req in (_ap.read(args.root, rec.run_id) or {}).get("requests", []):
            if req["status"] == "pending":
                print(f"── approval needed for {req['tool_id']}.{req['operation']} by "
                      f"{', '.join(req['approvers']) or 'a person'}: keelspec approvals "
                      f"approve {rec.run_id} {req['step']} --by NAME, then "
                      f"keelspec run --resume {rec.run_id}", file=sys.stderr)
    if result.final_answer:
        print(result.final_answer)
    return 0 if rec.outcome == "completed" else 1


def _run_workflow(args, config, bundle, provenance, settings, executor) -> int:
    from .runtime import approvals as _ap
    from .runtime.agent import ApprovalPending
    from .runtime.fixtures import ToolError
    from .runtime.router_client import RouterClient
    from .runtime.workflow import resume_workflow, run_workflow
    from .workflows import callable_ops

    kw = {"root": args.root, "router": RouterClient(settings.router), "executor": executor,
          "settings": settings, "prices": config.prices}
    try:
        if args.resume:
            result = resume_workflow(bundle, provenance, args.resume, **kw)
        else:
            try:
                inputs = json.loads(args.input) if args.input.strip().startswith("{") else None
            except ValueError:
                inputs = None
            if not isinstance(inputs, dict):
                print("a workflow's input is a JSON object, e.g. '{\"case_id\": \"88121\"}'",
                      file=sys.stderr)
                return 2
            wf = next((w for w in bundle.get("workflows", []) if w["id"] == args.agent), None)
            if wf is not None and hasattr(executor, "open"):
                # Every tool the workflow can reach, checked before anything runs (PAC-073).
                tools = {t["id"]: t for t in bundle.get("tools", [])}
                for tool_id in sorted({op.split(".", 1)[0] for op in callable_ops(
                        wf, tools, {a["id"]: a for a in bundle.get("agents", [])})}):
                    executor.open(tools[tool_id])
            result = run_workflow(bundle, provenance, args.agent, inputs, **kw)
    except (KeyError, ApprovalPending) as exc:
        print(str(exc).strip("'\""), file=sys.stderr)
        return 1
    except ToolError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    rec = result.record
    print(f"── workflow run {rec['run_id']}: {rec['outcome']}", file=sys.stderr)
    print(f"── path: {' -> '.join(rec['path']) or '(none)'}", file=sys.stderr)
    if rec["outcome"] == "awaiting_approval":
        for req in (_ap.read(args.root, rec["run_id"]) or {}).get("requests", []):
            if req["status"] == "pending":
                print(f"── {req['operation']} needs {', '.join(req['approvers']) or 'a person'}: "
                      f"keelspec approvals approve|reject {rec['run_id']} {req['step']} "
                      f"--by NAME, then keelspec run --resume {rec['run_id']}", file=sys.stderr)
        paused = next((s for s in rec["steps"] if s["outcome"] == "awaiting_approval"), None)
        if paused:
            print(f"── step {paused['step']}'s agent run {paused['agent_run_id']} is waiting: "
                  f"keelspec approvals list, then keelspec run --resume {rec['run_id']}",
                  file=sys.stderr)
    if result.answer:
        print(result.answer)
    return 0 if rec["outcome"] in ("completed", "handed_off", "awaiting_approval") else 1


def _serve(args, config, registry) -> int:
    import os

    from .runtime.bundle import BundleRefused, load_bundle
    from .runtime.fixtures import FixtureExecutor
    from .runtime.router_client import RouterClient, RuntimeSettings
    from .runtime.serve import App, ServeRefused, build_mcp_server, make_server
    try:
        bundle, provenance = load_bundle(config, args.root, args.config, registry)
    except BundleRefused as exc:
        print(str(exc), file=sys.stderr)
        return 1
    report = engine.validate(config, args.root, registry)
    settings = RuntimeSettings.load(pathlib.Path(args.root) / args.runtime_config)
    if settings.router.problem():
        print(settings.router.problem(), file=sys.stderr)
        return 2
    if args.fixtures:
        try:
            FixtureExecutor.from_scenario(bundle, args.fixtures)
        except KeyError as exc:
            print(str(exc).strip("'\""), file=sys.stderr)
            return 2

        def executor_factory():
            return FixtureExecutor.from_scenario(bundle, args.fixtures)
    else:
        # Imported when a run needs it, and checked below once it is known there
        # is something to serve: "nothing is deployed" is the answer no install
        # fixes, so it is the one to give first.
        def executor_factory():
            from .runtime.mcp_client import MCPExecutor
            return MCPExecutor(args.root)
    try:
        app = App(root=pathlib.Path(args.root), bundle=bundle, provenance=provenance,
                  validation={"ok": report.ok, "errors": len(report.errors),
                              "warnings": len(report.warnings)},
                  settings=settings, router_factory=lambda: RouterClient(settings.router),
                  executor_factory=executor_factory, prices=config.prices,
                  run_token=os.environ.get("KEELSPEC_SERVE_TOKEN") or None,
                  approve_token=os.environ.get("KEELSPEC_APPROVER_TOKEN") or None,
                  any_status=args.any_status)
        if not app.servable():
            print("no agent has status: deployed, so there is nothing to serve "
                  "(--any-status serves them anyway, for a demo)", file=sys.stderr)
            return 1
        if not args.fixtures:
            try:
                import mcp  # noqa: F401

                from .runtime import mcp_client  # noqa: F401
            except ImportError:
                print("serving against tool servers needs the runtime extra:\n\n"
                      "    pip install 'keelspec[runtime]'\n\nor serve offline with "
                      "--fixtures SCN-id", file=sys.stderr)
                return 2
        if args.mcp:
            build_mcp_server(app).run()
            return 0
        server = make_server(app, args.host, args.port)
    except (ServeRefused, ImportError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    host, port = server.server_address[:2]
    print(f"── serving {', '.join(sorted(app.servable()))} on http://{host}:{port} "
          f"(bundle {provenance.get('bundle_sha256', '')[:12]})", file=sys.stderr)
    if not app.approve_token:
        print("── approvals over HTTP are off (no KEELSPEC_APPROVER_TOKEN); sign with "
              "keelspec approvals approve", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def _gateway(args, config, registry) -> int:
    import os

    from .runtime.bundle import BundleRefused, load_bundle
    try:
        bundle, provenance = load_bundle(config, args.root, args.config, registry)
    except BundleRefused as exc:
        print(str(exc), file=sys.stderr)
        return 1
    agent = next((a for a in bundle.get("agents", []) if a.get("id") == args.agent), None)
    if agent is None:
        print(f"no agent {args.agent} in the bundle", file=sys.stderr)
        return 2
    if agent.get("status") != "deployed" and not args.any_status:
        print(f"{args.agent} is {agent.get('status') or 'not deployed'}; only deployed "
              "agents are served (--any-status serves it anyway, for a demo)", file=sys.stderr)
        return 1
    try:
        import anyio

        from .runtime import gateway as G
        from .runtime.mcp_client import MCPExecutor
    except ImportError:
        print("the gateway needs the runtime extra:\n\n    pip install 'keelspec[runtime]'",
              file=sys.stderr)
        return 2
    token = os.environ.get("KEELSPEC_GATEWAY_TOKEN") or None
    try:
        if args.http:
            G.check_tokens(args.host, token, os.environ.get("KEELSPEC_APPROVER_TOKEN") or None)
        gw = G.Gateway(args.root, bundle, provenance, args.agent, MCPExecutor(args.root),
                       key=G.load_key(args.root), ttl=args.approval_ttl)
    except (G.GatewayRefused, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    try:
        gw.open()                                   # a drifted server refuses (PAC-073)
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        gw.close()
        return 1
    if G.key_file_exposed(args.root):
        print("── .keelspec/gateway.key is not ignored by git: add it to .gitignore, or set "
              "KEELSPEC_GATEWAY_KEY", file=sys.stderr)
    names = ", ".join(sorted(gw.ap.tools))
    print(f"── gateway for {args.agent} in front of {names} (bundle "
          f"{provenance.get('bundle_sha256', '')[:12]}, session {gw.run_id})", file=sys.stderr)
    try:
        if args.http:
            import uvicorn
            print(f"── streamable HTTP on http://{args.host}:{args.port}/mcp", file=sys.stderr)
            uvicorn.run(G.http_app(gw, host=args.host, token=token), host=args.host,
                        port=args.port, log_level="warning")
        else:
            anyio.run(G.serve_stdio, gw)
    except KeyboardInterrupt:
        pass
    finally:
        gw.close()
    return 0


def _tool_records(args, config) -> dict[str, dict] | None:
    if "agents" not in config.presets:
        print("product.config.yaml does not enable `presets: [agents]`; there are no "
              "TOOL- artifacts", file=sys.stderr)
        return None
    return {r["id"]: r for r in engine.load(config, args.root).get("tools", []) if r.get("id")}


def _tools(args, config) -> int:
    tools = _tool_records(args, config)
    if tools is None:
        return 2
    if args.action == "import":
        return _tools_import(args, config, tools)
    unknown = [t for t in args.tool_ids if t not in tools]
    if unknown:
        print(f"no tool {', '.join(unknown)} (known: {', '.join(sorted(tools)) or 'none'})",
              file=sys.stderr)
        return 2

    if args.action == "scaffold":
        from .runtime.scaffold import scaffold
        if len(args.tool_ids) != 1:
            print("tools scaffold takes exactly one TOOL id", file=sys.stderr)
            return 2
        try:
            written = scaffold(tools[args.tool_ids[0]], args.root, args.out, args.force)
        except FileExistsError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        for path in written:
            print(f"wrote {path}")
        return 0

    try:
        import mcp  # noqa: F401

        from .runtime.mcp_client import MCPExecutor, drift
    except ImportError:
        print("tools check connects to MCP servers and needs the runtime extra:\n\n"
              "    pip install 'keelspec[runtime]'\n", file=sys.stderr)
        return 2
    from .diagnostics import Report
    from .runtime.fixtures import ToolError
    report, unreachable = Report(), []
    with MCPExecutor(args.root) as ex:
        for tool_id in args.tool_ids or sorted(tools):
            tool = tools[tool_id]
            try:
                names = ex.tool_names(tool)
            except ToolError as exc:
                unreachable.append(str(exc))
                continue
            for problem in drift(tool, names):
                report.add("PAC-073", problem, tool.get("_file", ""), field="operations")
    if args.as_json:
        json.dump({"findings": [{"code": d.code, "where": d.where, "message": d.message}
                                for d in report.diagnostics],
                   "unreachable": unreachable}, sys.stdout, indent=2)
        sys.stdout.write("\n")
    else:
        for d in report.diagnostics:
            print(d.render())
        for line in unreachable:
            print(f"cannot check: {line}")
        checked = len(args.tool_ids or tools) - len(unreachable)
        print(f"keelspec tools: {checked} server(s) checked, {len(report.diagnostics)} "
              f"PAC-073 finding(s), {len(unreachable)} unreachable", file=sys.stderr)
    return 1 if report.diagnostics or unreachable else 0


def _tools_import(args, config, tools: dict[str, dict]) -> int:
    from .runtime import tool_import as ti

    tool_id, command = (args.tool_ids[0] if args.tool_ids else ""), args.tool_ids[1:]
    sources = [s for s in (args.mcp, args.url, args.openapi) if s]
    if not tool_id.startswith("TOOL-") or len(sources) != 1 or bool(command) != bool(args.mcp):
        print("usage: keelspec tools import TOOL-x (--mcp -- CMD [ARGS...] | --url URL | "
              "--openapi FILE) [--check]", file=sys.stderr)
        return 2
    path = pathlib.Path(args.root) / config.product_dir / "tools" / f"{tool_id}.md"
    if args.import_check and tool_id not in tools:
        print(f"no tool {tool_id} to check; import it first", file=sys.stderr)
        return 2
    if not args.import_check and path.exists():
        print(f"{path} exists; tools import never overwrites a TOOL- file. Use --check to "
              "see what changed at the source.", file=sys.stderr)
        return 1
    try:
        if args.openapi:
            title, ops = ti.from_openapi(pathlib.Path(args.root) / args.openapi)
            transport, server, placeholder = "stdio", {"todo": ti.PLACEHOLDER}, True
            source = f"the OpenAPI file {pathlib.Path(args.openapi).as_posix()}"
        else:
            try:
                import mcp  # noqa: F401
            except ImportError:
                print("tools import --mcp and --url connect to an MCP server and need the "
                      "runtime extra:\n\n    pip install 'keelspec[runtime]'\n", file=sys.stderr)
                return 2
            if args.url:
                transport, server = "http", {"url": args.url}
                source = f"the MCP server at {args.url}"
            else:
                transport, server = "stdio", {"command": command[0], "args": command[1:]}
                source = "the MCP server `" + " ".join(command) + "`"
            title, placeholder = "", False
            ops = ti.from_mcp(tool_id, transport, server, args.root)
    except ti.ImportError_ as exc:
        print(f"cannot import {tool_id}: {exc}", file=sys.stderr)
        return 1
    if args.import_check:
        changes = ti.check(tools[tool_id], ops)
        for line in changes:
            print(line)
        print(f"keelspec tools import --check: {len(changes)} change(s) at the source",
              file=sys.stderr)
        return 1 if changes else 0
    if not server.get("args") and "command" in server:
        server.pop("args")
    text = ti.render(tool_id, title=args.title or title, transport=transport, server=server,
                     source=source, ops=ops, placeholder=placeholder)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    writes = sum(o["side_effects"] == "write" for o in ops)
    print(f"wrote {path.as_posix()}: {len(ops)} operation(s), {len(ops) - writes} read, "
          f"{writes} write. Review the comments at its top, then run keelspec build.")
    return 0


def _eval(args, config, registry) -> int:
    import dataclasses
    from datetime import datetime, timezone

    from .runtime import evals
    from .runtime.bundle import BundleRefused, load_bundle
    from .runtime.router_client import RouterClient, RuntimeSettings
    from .runtime.simulate import select

    if args.runs < 1:
        print("--runs must be at least 1", file=sys.stderr)
        return 2
    root = pathlib.Path(args.root)
    settings = RuntimeSettings.load(root / args.runtime_config)
    if settings.router.problem():
        print(settings.router.problem(), file=sys.stderr)
        return 2
    eval_settings = evals.EvalSettings.load(root / args.runtime_config)
    if args.max_cost_usd is not None:
        if args.max_cost_usd <= 0:
            print("--max-cost-usd must be more than 0", file=sys.stderr)
            return 2
        named = [m for m in (settings.router.model, eval_settings.judge_model)
                 if m and m != "auto"]
        missing = [m for m in named if m not in config.prices]
        if not config.prices or missing:
            print("--max-cost-usd needs a price for every model it could be charged for, "
                  "and product.config.yaml has " +
                  (f"none for {', '.join(missing)}" if missing else "no prices") +
                  ". Without one the limit could not be enforced.", file=sys.stderr)
            return 2
    try:
        bundle, provenance = load_bundle(config, args.root, args.config, registry,
                                         ignore=("PAC-076",))
    except BundleRefused as exc:
        print(str(exc), file=sys.stderr)
        return 1
    try:
        scenarios = select(bundle, args.target)
        for scn in scenarios:
            evals.min_pass_rate(scn)
    except KeyError as exc:
        print(str(exc).strip("'\""), file=sys.stderr)
        return 2
    except evals.EvalRefused as exc:
        print(str(exc), file=sys.stderr)
        return 2
    baseline = None
    if args.baseline:
        try:
            baseline = json.loads((root / args.baseline).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"cannot read the baseline: {exc}", file=sys.stderr)
            return 2
    router = RouterClient(settings.router)
    judge = None
    if eval_settings.judge_model:
        judge = RouterClient(dataclasses.replace(settings.router,
                                                 model=eval_settings.judge_model))
    elif any(evals.rubric(s) for s in scenarios):
        print("note: judge rubrics are not scored: set eval.judge_model in "
              f"{args.runtime_config}", file=sys.stderr)
    print(evals.plan(scenarios, args.runs, judge is not None), file=sys.stderr)

    def progress(res, out):
        mark = {"pass": ".", "fail": "F", "inconclusive": "?"}[out.verdict]
        print(f"  {res.scenario_id} run {len(res.runs)}/{res.planned}: {mark}", file=sys.stderr)

    results, usage, stopped = evals.evaluate(
        bundle, provenance, scenarios, args.runs, router=router, judge=judge,
        prices=config.prices, max_cost_usd=args.max_cost_usd, progress=progress)
    for r in results:
        print(f"{r.verdict.upper():<12} {r.scenario_id}  ({r.target}): {r.count('pass')} of "
              f"{r.planned} passed, needs {r.min_pass_rate:.0%}")
        if r.breaches:
            print(f"      must_not_call ran in {r.breaches} of {len(r.runs)} runs")
        for failure in r.failures():
            print(f"      {failure}")
        for reason, n in r.reasons().items():
            print(f"      inconclusive: {reason} (in {n} of {len(r.runs)} runs)")
        if r.gaps():
            print(f"      fixture gap: {', '.join(r.gaps())} (add fixtures; not a model failure)")
        if r.judged:
            mean = f"{sum(r.scores) / len(r.scores):.1f}/5 over {len(r.scores)} run(s)" \
                if r.scores else "no scores returned"
            print(f"      judge (reported only, never gates): {mean}")
    record = evals.result_record(results, usage, stopped, root=root, provenance=provenance,
                                 requested_model=settings.router.model,
                                 judge_model=eval_settings.judge_model, runs=args.runs)
    cost = "unknown (no price for " + ", ".join(sorted(usage.unpriced)) + ")" \
        if usage.unpriced else f"${usage.cost_usd:.4f}"
    print(f"keelspec eval: {sum(r.verdict == 'pass' for r in results)}/{len(results)} "
          f"scenario(s) passed; served by {', '.join(sorted(usage.models)) or 'no model'}; "
          f"{usage.input_tokens} in / {usage.output_tokens} out tokens; cost {cost}",
          file=sys.stderr)
    if stopped:
        print(f"keelspec eval: {stopped}", file=sys.stderr)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = root / (args.out or f".keelspec/evals/eval-{stamp}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {out}", file=sys.stderr)
    if baseline is not None:
        for line in evals.compare(record, baseline):
            print(line)
    return 0 if record["result"] == "pass" else 1


def _simulate(args, config, registry) -> int:
    from datetime import datetime, timezone

    from .runtime import simulate as sim
    from .runtime.bundle import BundleRefused, load_bundle
    try:
        bundle, provenance = load_bundle(config, args.root, args.config, registry,
                                         ignore=("PAC-076",))
    except BundleRefused as exc:
        print(str(exc), file=sys.stderr)
        return 1
    try:
        results = sim.simulate(bundle, provenance, args.target)
    except KeyError as exc:
        print(str(exc).strip("'\""), file=sys.stderr)
        return 2
    for r in results:
        print(f"{'PASS' if r.passed else 'FAIL'}  {r.scenario_id}  ({r.agent_id}, "
              f"{r.outcome}, {r.steps} step(s))")
        for failure in r.failures:
            print(f"      {failure}")
        for note in r.notes:
            print(f"      note: {note}")
    passed = sum(r.passed for r in results)
    print(f"keelspec simulate: {passed}/{len(results)} scenario(s) passed "
          f"(model: {sim.SCRIPTED_MODEL})", file=sys.stderr)
    if args.junit:
        out = pathlib.Path(args.root) / args.junit
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(sim.junit(results), encoding="utf-8", newline="\n")
        print(f"wrote {out}", file=sys.stderr)
    if args.evidence is not None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        rel = args.evidence or f".keelspec/evidence/simulation-{stamp}.json"
        record = evidence.build_record(config, args.root, registry,
                                       simulation=sim.evidence_section(results, args.root,
                                                                       provenance))
        out = pathlib.Path(args.root) / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(evidence.render(record), encoding="utf-8", newline="\n")
        print(f"wrote {out}", file=sys.stderr)
    return 0 if passed == len(results) else 1


def _approvals(args) -> int:
    from .runtime import approvals
    if args.action == "list":
        for r in approvals.all_requests(args.root):
            who = f" by {r['approved_by']}" if r["approved_by"] else ""
            print(f"{r['run_id']}  step {r['step']}  {r['tool_id']}.{r['operation']}  "
                  f"{r['status']}{who}")
            if r.get("summary"):
                print(f"    arguments: {approvals.summary_text(r['summary'])}")
        return 0
    if not args.run_id:
        print(f"approvals {args.action} needs a run id", file=sys.stderr)
        return 2
    if args.action == "show":
        data = approvals.read(args.root, args.run_id)
        if data is None:
            print(f"no approval requests for run {args.run_id}", file=sys.stderr)
            return 1
        sys.stdout.write(json.dumps(data, indent=2) + "\n")
        return 0
    if args.step is None:
        print(f"approvals {args.action} needs a step number", file=sys.stderr)
        return 2
    decide = approvals.approve if args.action == "approve" else approvals.reject
    try:
        req = decide(args.root, args.run_id, args.step, args.by)
    except (KeyError, ValueError) as exc:
        print(str(exc).strip("'\""), file=sys.stderr)
        return 1
    then = ("the client's next identical call runs it, once"
            if args.run_id.startswith("gateway-") else f"keelspec run --resume {args.run_id}")
    print(f"{req['status']} {req['tool_id']}.{req['operation']} at step {req['step']} as "
          f"{req['approved_by']}; now: {then}")
    return 0


def _intake(args, config) -> int:
    import difflib

    from . import intake

    if args.sync == bool(args.ticket):
        print("give a ticket to import, or --sync, not both", file=sys.stderr)
        return 2
    try:
        if args.ticket:
            plan = intake.plan_import(config, args.root, intake.fetch(args.ticket),
                                      args.feature_id)
            if plan.action == "error":
                print(plan.error, file=sys.stderr)
                return 1
            intake.apply(args.root, plan)
            print(f"wrote {plan.path} (status: draft; review it, then commit it with "
                  f"{intake.state_path(args.root, plan.feature)})")
            return 0

        if args.apply and intake.on_default_branch(args.root):
            print("refusing to --apply on the default branch: sync changes are proposals. "
                  "Switch to a branch, apply, commit, and open a pull request.", file=sys.stderr)
            return 2
        status = 0
        for feature in intake.tracked(args.root):
            plan = intake.plan_sync(config, args.root, feature)
            if plan.action == "unchanged":
                if args.apply and plan.ticket is not None:
                    intake.apply(args.root, plan)        # record the new revision
                print(f"{feature}: up to date")
            elif plan.action == "error":
                print(f"{feature}: {plan.error}", file=sys.stderr)
                status = 1
            elif plan.action == "conflict":
                print(f"{feature}: CONFLICT in {', '.join(plan.conflicts)}: changed both in "
                      f"{plan.ticket.key} and in the file since the last sync. A person "
                      f"decides; nothing was written.", file=sys.stderr)
                status = 1
            else:
                diff = difflib.unified_diff(
                    plan.old_text.splitlines(keepends=True), plan.new_text.splitlines(keepends=True),
                    fromfile=f"a/{feature}.md", tofile=f"b/{feature}.md")
                sys.stdout.write("".join(diff))
                if args.apply:
                    intake.apply(args.root, plan)
                    print(f"{feature}: updated from {plan.ticket.key}")
                else:
                    print(f"{feature}: {plan.ticket.key} changed (pass --apply on a branch to write it)")
        return status
    except intake.IntakeError as exc:
        print(f"intake: {exc}", file=sys.stderr)
        return 1


def _orchestrate(args, config, registry, feature: str, *, log=None,
                 emit: bool = True) -> tuple[int, dict | None]:
    """Run the line for one feature. Returns the exit code and, when a run happened,
    ``{"report", "saved", "branch"}``. ``emit=False`` keeps the report off stdout,
    for `keelspec line`, which runs several at once."""
    if log is None:
        def log(msg):
            print(msg, file=sys.stderr)
    resolutions = _pairs(args.resolve, "--resolve", "ID=ANSWER")
    approved = _pairs(args.approve, "--approve", "ROLE=NAME")
    if resolutions is None or approved is None:
        return 2, None

    builder = None
    isolate = getattr(args, "isolate", False)
    if args.dry_run:
        runner = orchestration.StubRunner()
        if args.builder != "keelspec":
            log(f"--dry-run: the {args.builder} builder is not invoked")
    elif args.builder != "keelspec" or isolate:
        # An external agent builds; every other station is unchanged, so Test,
        # the critics and Triage judge it exactly as they judge the built-in one.
        from .builders import BUILDERS, protected_paths
        from .runners import ClaudeRunner
        builder = BUILDERS[args.builder](
            args.root, fallback=ClaudeRunner(),
            protected=protected_paths(config, config_path=args.config,
                                      plugin=args.plugin_rel))
        runner = builder
    else:
        # Develop needs tools; every other station is one structured call.
        from .coding import CodingRunner
        runner = CodingRunner(root=args.root, write=args.write)

    # The project's checks run where the change lives: the builder's worktree, or your
    # tree when the built-in builder writes to it directly.
    delivery = config.delivery
    line_checks = None
    if delivery is not None and delivery.checks is not None and not args.dry_run:
        from .checks import LineChecks
        stamp_dir = orchestration._now().replace("-", "").replace(":", "")
        evidence = orchestration.run_path(args.root, feature, stamp_dir).with_suffix("")
        evidence = evidence.with_name(evidence.name + "-evidence")
        if builder is not None:
            line_checks = LineChecks(delivery.checks, lambda: builder.workdir,
                                     evidence_dir=evidence)
            builder.after_step = line_checks.fast
        elif args.write:
            line_checks = LineChecks(delivery.checks, lambda: pathlib.Path(args.root),
                                     evidence_dir=evidence)
            runner.after_write = line_checks.fast

    extra_lens = None
    extra_vendor = ""
    if args.cross_provider:
        from .runners import CrossProviderLens
        lens = CrossProviderLens()
        extra_vendor = lens.model.split("/", 1)[0]
        if not lens.enabled:
            log("cross-provider lens skipped: OPENROUTER_API_KEY not set")
        else:
            extra_lens = lens.verdict

    # The human gate as a file: answers a person has already written win over
    # anything passed on the command line only where the flag is absent.
    stored = orchestration.read_resolutions(args.root, feature)
    stored.update(resolutions)
    resolutions = stored

    approvals = {a["role"]: a for a in
                 orchestration.read_approvals(args.root, feature)}
    stamp = orchestration._now()
    approvals.update({role: {"role": role, "by": name, "at": stamp}
                      for role, name in approved.items()})

    try:
        bundle = engine.load(config, args.root)
    except Exception:
        bundle = {}
    brief = _brief(config, bundle, feature) if bundle else ""
    # What the feature already names -- its code, specs, governing records -- read
    # only where product.config.yaml says to look (delivery.context).
    from .context import gather
    gathered = gather(config, bundle, risk.find(bundle, feature) if bundle else None,
                      args.root)
    if gathered.read_anything:
        log(f"── context: {len(gathered.files)} file(s), {len(gathered.records)} "
            f"record(s) read" + (f", {len(gathered.omitted)} named but not read"
                                 if gathered.omitted else ""))

    # The tier decides lenses, approvers and repair bounds; a flag given on this
    # command line still wins, and the report records the tier either way.
    assessment = risk.assess_artifact(config, bundle, feature)
    options = assessment.orchestrator_options()
    if assessment.tier is not None and assessment.tier.independent_critic                 and not args.dry_run:
        # Native critics run on Claude (anthropic); the built-in builder does too.
        builder_vendor = builder.vendor if builder is not None else "anthropic"
        critic_vendors = {"anthropic"} | ({extra_vendor} if extra_lens else set())
        if not critic_vendors - {builder_vendor}:
            log(f"risk tier '{assessment.tier.name}' requires a critic outside the "
                  f"builder's vendor ({builder_vendor}). Add --cross-provider with "
                  "OPENROUTER_API_KEY, or use a builder from another vendor.")
            return 2, None
    # PAC-096: the highest tier needs mutation evidence or a reason it has none. A
    # config problem no repair round can fix, so the line refuses before building.
    from .slop import mutation_default
    default = mutation_default(delivery, assessment.tier)
    if default is not None and default["result"] == "missing" and not args.dry_run:
        log(f"risk tier '{assessment.tier.name}' is the highest and requires mutation "
            "evidence (PAC-096). Declare a source with kind: mutation in delivery.evidence "
            "and list it in the tier's require_evidence, or set mutation_waived to the "
            "reason. Run keelspec validate to see it.")
        return 2, None
    if args.no_clean:
        options["clean"] = False
    if args.max_repair is not None:
        options["max_repair"] = args.max_repair
    if options["risk"].get("tier"):
        log(f"── risk tier: {options['risk']['tier']} "
              f"(score {options['risk']['score']})")

    agent_hooks: dict = {}
    if "agents" in config.presets and any(
            a.get("id") == feature for a in bundle.get("agents", [])):
        # A governed agent: ST-04c scaffolds missing tool servers (only with
        # --write, never on a dry run) and the policy lens joins Verify. Both read
        # the tree as it is when they run, after Develop.
        from .runtime.policy_lens import policy_lens
        from .runtime.scaffold import tool_gaps
        write_servers = args.write and not args.dry_run
        agent_hooks = {
            "deterministic_lenses": {"policy": lambda: policy_lens(
                engine.load(config, args.root), feature)},
            "tools_station": lambda: tool_gaps(
                engine.load(config, args.root), feature, args.root,
                write=write_servers),
        }
        log("── governed agent: ST-04c Tools and the policy lens join the line")
    # Required evidence for this tier joins Verify as the `evidence` lens. It fails
    # closed: a tier that requires evidence with nowhere to run it refutes.
    line_evidence = None
    from .gate_evidence import LineEvidence, required
    needed = required(delivery, assessment.tier)
    if needed and not args.dry_run:
        workdir = (lambda: builder.workdir) if builder is not None else \
            (lambda: pathlib.Path(args.root)) if args.write else None
        line_evidence = LineEvidence(needed, workdir, product_dir=config.product_dir)
        agent_hooks["deterministic_lenses"] = {**agent_hooks.get("deterministic_lenses", {}),
                                               "evidence": line_evidence.lens}
        log("── required evidence: " + ", ".join(s.id for s in needed) + " joins Verify")
    # Slop signals join Verify on every change that has somewhere to read it. They
    # warn; only a signal the tier blocks refutes (FEAT-slop-signals).
    line_slop = None
    if not args.dry_run:
        from .slop import LineSlop
        slop_dir = (lambda: builder.workdir) if builder is not None else \
            (lambda: pathlib.Path(args.root)) if args.write else None
        tier_slop = getattr(assessment.tier, "slop", None)
        if slop_dir is not None or (tier_slop is not None and tier_slop.block):
            line_slop = LineSlop(getattr(delivery, "slop", None), assessment.tier, slop_dir)
            agent_hooks["deterministic_lenses"] = {
                **agent_hooks.get("deterministic_lenses", {}), "slop-signals": line_slop.lens}
    if line_checks is not None and line_checks.lenses():
        agent_hooks["deterministic_lenses"] = {**agent_hooks.get("deterministic_lenses", {}),
                                               **line_checks.lenses()}
        log("── checks: " + ", ".join(line_checks.lenses()) + " join Verify")

    try:
        orchestrator = orchestration.Orchestrator(
            runner, brief=brief, context=gathered.text, resolutions=resolutions,
            extra_lens=extra_lens, approvals=list(approvals.values()),
            on_phase=lambda phase: log(f"── {phase}"),
            **options, **agent_hooks,
        )
    except ValueError as exc:
        log(f"product.config.yaml delivery policy: {exc}")
        return 2, None
    try:
        report = orchestrator.run(feature)
    except BaseException:
        if builder is not None:
            builder.finish(None)          # never leave a stray worktree behind
        raise
    if gathered.read_anything or gathered.omitted:
        report.context = gathered.manifest()
    if line_evidence is not None:
        report.evidence = line_evidence.to_list()
    from .slop import summary_text
    if default is not None and not args.dry_run:      # a waiver, with its reason
        report.evidence = [*report.evidence, default]
    if line_slop is not None and line_slop.record:
        report.slop = line_slop.record
        if line_slop.record.get("warned"):
            report.notes.append("slop signals (warn): " + summary_text(line_slop.record))

    # Who approves it. The change review and eligibility are code; the AI approver is
    # asked only when they all pass, and can only refuse.
    top = None
    if report.status == "proposed":
        from . import approval
        change, patch = builder.measure() if builder is not None else (None, "")
        reviewed = None
        if change:
            from .builders import protected_paths
            reviewed = approval.review(change, delivery, protected_paths(
                config, config_path=args.config, plugin=args.plugin_rel))
            report.change = {**change, "review": reviewed}
            top = builder.worktree.top
        report.approval = approval.decide(report, assessment.tier, change, reviewed,
                                          runner=runner, brief=brief, patch=patch)
        if report.approval["route"] == "ai":
            report.notes.append(
                "approved by the AI approver: the change review found it low risk and the "
                "approver agreed. It may merge without a person's review once "
                "`keelspec merge-check` passes in CI.")
            log("── approval: AI approver (low risk)")
        else:
            log("── approval: needs a person -- " + "; ".join(report.approval["reasons"][:3]))
    if line_checks is not None:
        report.checks = line_checks.to_dict()

    if builder is not None:
        stamp = orchestration._now().replace("-", "").replace(":", "")
        patch = orchestration.run_path(args.root, feature, stamp).with_suffix(".patch")
        try:
            for note in builder.finish(report, write=args.write and
                                       report.status == "proposed", patch_path=patch):
                report.notes.append(note)
                log(f"── {note}")
            if args.write and report.status != "proposed" and report.builder.get("patch"):
                report.notes.append("--write was given, but the line did not propose "
                                    "this change, so it was not applied")
        except Exception as exc:          # applying can fail on a dirty tree
            report.notes.append(f"the {args.builder} change could not be applied: {exc}")
            log(f"── could not apply the change: {exc}")
        if builder.vendor == "anthropic" and extra_lens is None:
            # The native critics run on Claude too. Say so on the record; a
            # tier that needs independence should add --cross-provider.
            report.notes.append(
                "the builder and every critic share a model vendor (anthropic); "
                "add --cross-provider for a critic outside the builder's family")

    if report.status == "blocked":
        path = orchestration.write_questions(
            args.root, feature,
            [q for q in report.questions if not orchestration.is_advisory(q)],
            required_roles=orchestrator.required_approvers,
            advisory=report.advisory, assumed=report.assumed)
        if report.disambiguation:
            log(f"\nHuman gate: {report.gate_summary()}")
        if report.approvals_missing:
            log("Human gate: the spec needs accepting by "
                  + ", ".join(report.approvals_missing) + ".")
        log(f"Complete {path}, then run this again.")

    saved = orchestration.save_report(args.root, report)
    log(f"── run saved to {saved}")
    branch = ""
    if getattr(args, "branch", False) and report.change and top is not None:
        from . import approval
        route = (report.approval or {}).get("route")
        message = (f"{feature}: proposed by the KeelSpec line\n\n"
                   f"Risk tier: {report.risk.get('tier') or 'none'}. Approval: "
                   + ("the AI approver (low risk)." if route == "ai"
                      else "needs a person's review.")
                   + f"\n\nKeelSpec-Run: {saved.stem}\n")
        try:
            branch = approval.make_branch(top, report.change, saved, f"keelspec/{feature}",
                                          message)
            log(f"── branch {branch}: the change and its run record, ready to push")
        except Exception as exc:
            log(f"── could not create a branch: {exc}")
    elif report.status == "proposed":
        if getattr(args, "branch", False):
            log("── --branch needs a change measured in a worktree: use an external "
                "builder or --isolate")
        # The link from this run to the PR that merges it, for cost per merged PR.
        log(f"── when you commit this change, add the trailer:  KeelSpec-Run: {saved.stem}")

    if not emit:
        return (0 if report.status == "proposed" else 1), {
            "report": report, "saved": saved, "branch": branch}
    text = report.render()
    if args.output:
        out = pathlib.Path(args.root) / args.output
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {out}")
    else:
        sys.stdout.write(text)

    # blocked, refuted and needs-human are all non-zero: nothing was proposed.
    return (0 if report.status == "proposed" else 1), {
        "report": report, "saved": saved, "branch": branch}


def _line(args, config, registry) -> int:
    import copy

    from . import line
    if args.reviewed:
        sup = line.Supervisor(args.root, lambda f: (1, None))
        if not sup.mark_reviewed(args.reviewed, args.by):
            print(f"{args.reviewed} is not in the ledger", file=sys.stderr)
            return 2
        print(f"{args.reviewed}: reviewed")
        return 0
    features = list(dict.fromkeys(args.features))
    if args.status:
        try:
            bundle = engine.load(config, args.root)
        except Exception as exc:
            print(f"the product does not load: {exc}", file=sys.stderr)
            return 1
        kind = config.intake.type if config.intake else "features"
        features += [r["id"] for r in bundle.get(kind, [])
                     if str(r.get("status")) == args.status and r["id"] not in features]
    if not features:
        ledger = line.load(args.root)
        sys.stdout.write(json.dumps(ledger, indent=2) + "\n" if args.as_json
                         else line.render(ledger))
        return 0

    def run_one(feature: str):
        one = copy.copy(args)
        one.feature, one.resolve, one.approve = feature, [], []
        one.max_repair, one.write, one.no_clean, one.output = None, False, False, None
        one.isolate = True                        # every feature gets its own worktree

        def log(msg: str) -> None:
            print(msg.replace("── ", f"── [{feature}] ", 1), file=sys.stderr)
        return _orchestrate(one, config, registry, feature, log=log, emit=False)

    capacity = config.delivery.review_capacity if config.delivery else None
    sup = line.Supervisor(args.root, run_one, parallel=args.parallel,
                          review_capacity=capacity,
                          log=lambda m: print(m, file=sys.stderr))
    ledger = sup.run(features)
    sys.stdout.write(json.dumps(ledger, indent=2) + "\n" if args.as_json
                     else line.render(ledger))
    statuses = {ledger["features"][f].get("status") for f in features}
    return 0 if statuses <= {"proposed"} else 1


def _split_server_command(argv: list[str]) -> tuple[list[str], list[str]]:
    """``tools import TOOL-x --mcp -- CMD ARGS``: everything after the first ``--`` is
    the server's command, kept out of argparse, which cannot take it after a ``*``
    positional. Only for ``tools import``; every other command parses ``--`` itself."""
    if "--" in argv and "tools" in argv and "import" in argv \
            and argv.index("tools") < argv.index("import") < argv.index("--"):
        cut = argv.index("--")
        return argv[:cut], argv[cut + 1:]
    return argv, []


def main(argv: list[str] | None = None) -> int:
    argv, server_command = _split_server_command(list(sys.argv[1:] if argv is None else argv))
    args = _build_parser().parse_args(argv)
    if server_command:
        args.tool_ids = [*args.tool_ids, *server_command]
    config_path = f"{args.root}/{args.config}" if args.root != "." else args.config
    config = load_config(config_path)
    args.plugin = resolve_plugin(args.plugin, config, config_path)
    args.plugin_rel = plugin_relpath(args.plugin, args.root)
    registry = load_plugin(args.plugin)

    if args.cmd == "validate" and args.watch:
        if args.as_json:
            # A tick-per-document JSON stream is not a format anything consumes.
            # Editors want the language server; CI wants one-shot --json.
            print("--watch and --json are mutually exclusive", file=sys.stderr)
            return 2
        from .watch import watch
        return watch(config_path, args.root, registry)

    if args.cmd == "lsp":
        from .lsp import serve
        return serve(args.config, args.root, args.plugin)

    if args.cmd == "mcp":
        from .mcp import serve
        return serve(args.config, args.root, args.plugin)

    if args.cmd == "ui":
        from .ui import serve as serve_ui
        return serve_ui(args.config, args.root, args.plugin, args.host, args.port,
                        args.open_browser)

    if args.cmd == "build":
        for path in engine.build(config, args.root, registry):
            print(f"wrote {path}")
        return 0

    if args.cmd == "orchestrate":
        return _orchestrate(args, config, registry, args.feature)[0]

    if args.cmd == "line":
        return _line(args, config, registry)

    if args.cmd == "slop":
        from . import slop
        tier = None
        if args.feature and args.tier:
            print("slop: give --feature or --tier, not both", file=sys.stderr)
            return 2
        if args.tier:
            tiers = getattr(config.delivery, "tiers", None) or []
            tier = next((t for t in tiers if t.name == args.tier), None)
            if tier is None:
                names = ", ".join(t.name for t in tiers) or "none"
                print(f"slop: no tier named {args.tier!r} in delivery.tiers "
                      f"(declared: {names})", file=sys.stderr)
                return 2
        if args.feature:
            try:
                tier = risk.assess_artifact(config, engine.load(config, args.root),
                                            args.feature).tier
            except Exception as exc:
                print(f"slop: cannot assess {args.feature}: {exc}", file=sys.stderr)
                return 2
        cfg = getattr(config.delivery, "slop", None)
        try:
            analysis = slop.analyse(args.root, args.base, committed=args.base is not None,
                                    min_lines=getattr(cfg, "min_lines", slop.MIN_LINES)
                                    if cfg is not None else slop.MIN_LINES)
        except ValueError as exc:
            print(f"slop: {exc}", file=sys.stderr)
            return 2
        record = slop.judge(analysis, cfg, tier)
        if args.as_json:
            sys.stdout.write(json.dumps(record, indent=2, sort_keys=True) + "\n")
        else:
            print(f"slop signals: {slop.summary_text(record)}")
            for hit in record["findings"]:
                print(f"  {hit['signal']}: {hit['file']}:{hit['line']}")
            if record["findings_omitted"]:
                print(f"  ... and {record['findings_omitted']} more")
            st = record["stats"]
            print(f"moved lines: {st['moved_lines']}   churned lines: "
                  f"{st['churned_lines'] if st['churned_lines'] is not None else 'n/a'}   "
                  f"added {st['added_lines']}, removed {st['removed_lines']}")
            if record["blocked"]:
                print("blocked in this tier: " + ", ".join(record["blocked"]))
        return 1 if record["blocked"] else 0

    if args.cmd == "merge-check":
        from .approval import merge_check
        ok, reasons, info = merge_check(config, args.root, args.base, run=args.run,
                                        config_path=args.config, plugin=args.plugin_rel)
        if args.as_json:
            sys.stdout.write(json.dumps({"ok": ok, "reasons": reasons, **info},
                                        indent=2) + "\n")
        elif ok:
            print(f"merge-check: {info.get('run')} is AI-approved and low risk; the pull "
                  "request may merge without a person's review")
        else:
            print("merge-check: needs a person's review")
            for reason in reasons:
                print(f"  - {reason}")
        if not args.as_json:
            for ev in info.get("evidence") or []:
                line = f"  evidence {ev['id']}: {ev['result']} ({ev['reason']})"
                trusted = (ev.get("trust") or {}).get("actions_app")
                if trusted:
                    line += ("\n    accepted from the GitHub Actions app on the team's word: "
                             f"{trusted}")
                print(line)
        return 0 if ok else 1

    if args.cmd == "kaizen":
        from . import kaizen
        path, found = kaizen.write(args.root, last=args.last)
        print(f"wrote {path} from {found['runs']} run(s)")
        return 0

    if args.cmd == "policy":
        from .runtime.policy import explain
        try:
            call_args = json.loads(args.args)
        except ValueError as exc:
            print(f"args must be a JSON object: {exc}", file=sys.stderr)
            return 2
        try:
            out = explain(engine.load(config, args.root), args.agent, args.tool,
                          args.operation, call_args)
        except KeyError as exc:
            print(str(exc).strip("'\""), file=sys.stderr)
            return 2
        sys.stdout.write(json.dumps(out, indent=2) + "\n")
        return 0

    if args.cmd == "intake":
        return _intake(args, config)

    if args.cmd == "run":
        return _with_telemetry(_run_agent, args, config, registry)

    if args.cmd == "approvals":
        return _approvals(args)

    if args.cmd == "tools":
        return _tools(args, config)

    if args.cmd == "gateway":
        return _gateway(args, config, registry)

    if args.cmd == "serve":
        return _with_telemetry(_serve, args, config, registry)

    if args.cmd == "simulate":
        return _with_telemetry(_simulate, args, config, registry)

    if args.cmd == "eval":
        return _with_telemetry(_eval, args, config, registry)

    if args.cmd == "inventory":
        from . import inventory
        if "agents" not in config.presets:
            print("keelspec inventory needs `presets: [agents]` in product.config.yaml",
                  file=sys.stderr)
            return 2
        text = inventory.render(inventory.rows(engine.load(config, args.root), args.root),
                                args.format)
        if args.output:
            out = pathlib.Path(args.root) / args.output
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text, encoding="utf-8", newline="\n")
            print(f"wrote {out}")
        else:
            sys.stdout.write(text)
        return 0

    if args.cmd == "runs" and args.action:
        from .runtime import records
        if args.action == "list":
            for r in records.list_runs(args.root):
                print(f"{r.run_id}  {r.agent_id}  {r.outcome}  {r.started_at}  "
                      f"{len(r.steps)} step(s)")
            return 0
        if not args.run_id:
            print("runs show needs a run id", file=sys.stderr)
            return 2
        try:
            rec = records.read(args.root, args.run_id)
        except (OSError, ValueError) as exc:
            print(f"cannot read run {args.run_id}: {exc}", file=sys.stderr)
            return 1
        sys.stdout.write(json.dumps(rec.to_dict(), indent=2, sort_keys=True) + "\n")
        return 0

    if args.cmd == "runs":
        evidence_dir = (pathlib.Path(args.root) / args.evidence if args.evidence
                        else metrics.evidence_dir(args.root))
        summary = metrics.summarise(
            metrics.load_runs(args.root), prices=config.prices,
            merged=metrics.merged_run_ids(args.root),
            evidence=metrics.load_evidence(evidence_dir), window_days=args.days)
        if args.as_json:
            sys.stdout.write(json.dumps(summary, indent=2, sort_keys=True) + "\n")
        else:
            sys.stdout.write(metrics.render_text(summary))
        return 0

    if args.cmd == "evidence":
        if args.verify:
            path = pathlib.Path(args.root) / args.verify
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                print(f"cannot read {path}: {exc}", file=sys.stderr)
                return 2
            problems = evidence.verify(record, args.root)
            if problems:
                print(f"EVIDENCE DOES NOT MATCH THIS TREE — {len(problems)} problem(s)\n")
                for problem in problems:
                    print(f"  {problem}")
                return 1
            made = record.get("generated_at", "?")
            print(f"evidence verified: every digest still matches (recorded {made})")
            return 0

        record = evidence.build_record(config, args.root, registry)
        text = evidence.render(record)
        if args.output:
            out = pathlib.Path(args.root) / args.output
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text, encoding="utf-8", newline="\n")
            print(f"wrote {out}")
        else:
            sys.stdout.write(text)
        # Same gating semantics as validate: an evidence record of a failing run is
        # still worth having, but CI must not go green because you asked for one.
        return 1 if record["result"] == "fail" else 0

    report = engine.validate(config, args.root, registry)
    counts = {name: len(recs) for name, recs in engine.load(config, args.root).items()}

    if getattr(args, "as_json", False):
        # Diagnostics are an API. Making a consumer regex the prose to find a code
        # defeats the point of having stable codes at all.
        json.dump(
            {
                "schema": "keelspec-report/1",
                "result": "pass" if report.ok else "fail",
                "counts": counts,
                "errors": len(report.errors),
                "warnings": len(report.warnings),
                "findings": [
                    {
                        "code": d.code,
                        "severity": d.severity,
                        "where": d.where,
                        "message": d.message,
                    }
                    for d in report.diagnostics
                ],
            },
            sys.stdout, indent=2, ensure_ascii=False, sort_keys=True,
        )
        sys.stdout.write("\n")
        return 1 if report.errors else 0

    for w in report.warnings:
        print(f"WARN  {w.render()}")
    for e in report.errors:
        print(f"ERROR {e.render()}")
    summary = ", ".join(f"{n} {c}" for n, c in counts.items())
    print(
        f"\nkeelspec: {summary} — "
        f"{len(report.errors)} error(s), {len(report.warnings)} warning(s)."
    )
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main())
