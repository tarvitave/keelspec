"""``keelspec gateway AGENT-x``: KeelSpec policies in front of tools, for an agent
built in any framework (FEAT-mcp-policy-gateway).

The gateway is an MCP server. It offers exactly the operations AGENT-x declares,
named ``TOOL-x__operation`` as ``keelspec run`` names them, and passes the calls its
policies permit to the tool servers the TOOL- files name. One process serves one
agent, fixed when it starts: a client cannot choose whose policies apply.

Every call is decided by ``policy.evaluate``, the engine ``keelspec run`` and
``policy explain`` use: deny beats approval beats redact beats allow, and no
matching policy denies. A denied call never reaches a tool server.

**Approvals outlive the session.** A call that needs approval does not run. The
client gets ``awaiting_approval`` and a request id, and the request is written to
``.keelspec/approvals/gateway-<agent>.json``, where ``keelspec approvals`` and
``keelspec ui`` list and sign it. Nothing on the MCP interface approves or rejects.
An approval covers one call: the same tool, operation and arguments, made once,
within ``ttl`` seconds of the approval (one hour by default). The client asks again
by making the same call. Changed arguments are a new request, and so is a call
after the approval has been used. The request stores a keyed digest of the
arguments (HMAC-SHA256 with the gateway key), so equal calls match without the
arguments being stored.

**An approved call that times out is not retried.** Its approval counts as used and
the request records the outcome as unknown: a write or a payment may have happened.

**Records.** Results pass through the same redaction and size limit as
``keelspec run``. Each session writes a run record of calls, decisions and outcomes,
with no arguments or results (I-8), at ``.keelspec/runs/<session>/run.json``, and
writes it before any call runs: if the record cannot be written, or the call cannot
be decided, the call is refused.

The key comes from ``KEELSPEC_GATEWAY_KEY`` or, failing that, from
``.keelspec/gateway.key``, which the gateway creates. Keep it out of git: with it,
someone holding an approvals file could test guesses at a call's arguments.
"""
from __future__ import annotations

import contextlib
import datetime
import hashlib
import hmac
import json
import os
import pathlib
import secrets
import sys
import threading
import time
import uuid
from collections.abc import Callable
from typing import Any

from . import approvals, records
from .agent import DEFAULT_MAX_RESULT_BYTES
from .fixtures import ToolError
from .policy import AgentPolicies, evaluate, offered_operations
from .records import RunRecord, StepRecord
from .redact import redact
from .router_client import parse_tool_name, tool_name

APPROVAL_TTL_SECONDS = 3600
KEY_ENV = "KEELSPEC_GATEWAY_KEY"


class GatewayRefused(RuntimeError):
    """The gateway will not start with this configuration."""


def approvals_id(agent_id: str) -> str:
    """The approvals file one agent's gateway requests live in."""
    return f"gateway-{agent_id}"


def load_key(root: str | pathlib.Path) -> bytes:
    """The key for argument digests: ``KEELSPEC_GATEWAY_KEY``, else a key file the
    first gateway creates under ``.keelspec/``."""
    env = os.environ.get(KEY_ENV)
    if env:
        return env.encode()
    path = pathlib.Path(root) / ".keelspec" / "gateway.key"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(secrets.token_hex(32) + "\n")
        except FileExistsError:
            pass                                    # another gateway made it first
    return path.read_text(encoding="utf-8").strip().encode()


def key_file_exposed(root: str | pathlib.Path) -> bool:
    """Whether ``.keelspec/gateway.key`` sits in a git repository that does not ignore
    it, so a ``git add -A`` would commit it."""
    import subprocess
    path = pathlib.Path(root) / ".keelspec" / "gateway.key"
    if os.environ.get(KEY_ENV) or not path.exists():
        return False
    try:
        proc = subprocess.run(["git", "check-ignore", "-q", str(path)], cwd=root,
                              capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 1                     # 0 ignored; 128 not a repository


def digest(key: bytes, tool_id: str, operation: str, args: Any) -> str:
    """A keyed digest of one call: equal calls give equal digests, and the arguments
    cannot be read back from it."""
    canonical = json.dumps({"tool": tool_id, "operation": operation, "args": args},
                           sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                           default=str)
    return "hmac-sha256:" + hmac.new(key, canonical.encode(), hashlib.sha256).hexdigest()


def _iso(ts: float) -> str:
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def _parse(stamp: str) -> float | None:
    try:
        return datetime.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=datetime.timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


class Gateway:
    """One agent's policies in front of its tools. ``call`` is synchronous and safe to
    use from several threads; the MCP layer (``build_server``) runs it off the event
    loop."""

    def __init__(self, root: str | pathlib.Path, bundle: dict, provenance: dict,
                 agent_id: str, executor: Any, *, key: bytes,
                 ttl: int = APPROVAL_TTL_SECONDS, clock: Callable[[], float] = time.time):
        self.root = pathlib.Path(root)
        self.provenance = provenance
        self.ap = AgentPolicies.from_bundle(bundle, agent_id)
        self.agent_id = agent_id
        self.executor = executor
        self.key = key
        self.ttl = int(ttl)
        self.clock = clock
        self.file_id = approvals_id(agent_id)
        started = clock()
        stamp = datetime.datetime.fromtimestamp(started, datetime.timezone.utc)
        self.run_id = f"gw-{stamp:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"
        self.started_at = _iso(started)
        self.steps: list[StepRecord] = []
        self.outcome = "running"
        self._lock = threading.Lock()
        try:
            self._write_record()
        except OSError as exc:
            raise GatewayRefused(f"cannot write the session record: {exc}") from exc

    # ── what is offered ──────────────────────────────────────────────────────
    def tools(self) -> list[dict]:
        """``name``, ``description`` and ``input_schema`` for every declared operation:
        the only tools a client is shown."""
        out = []
        for tool_id, op in offered_operations(self.ap):
            spec = next((o for o in self.ap.tools[tool_id].get("operations") or []
                         if isinstance(o, dict) and o.get("name") == op), {})
            schema = dict(spec.get("input_schema") or {})
            schema.setdefault("type", "object")
            schema.setdefault("properties", {})
            out.append({"name": tool_name(tool_id, op), "input_schema": schema,
                        "description": spec.get("description") or
                        f"{self.ap.tools[tool_id].get('title', tool_id)}: {op}"})
        return out

    def open(self) -> None:
        """Open every tool server now, so drift (PAC-073) refuses the start."""
        if hasattr(self.executor, "open"):
            for tool in self.ap.tools.values():
                self.executor.open(tool)

    def close(self) -> None:
        with self._lock:
            self.outcome = "completed"
            try:
                self._write_record()
            except OSError as exc:
                print(f"keelspec gateway: cannot write the session record: {exc}",
                      file=sys.stderr)
        close = getattr(self.executor, "close", None)
        if close:
            close()

    # ── the record ───────────────────────────────────────────────────────────
    def _write_record(self) -> None:
        records.write(self.root, RunRecord(
            run_id=self.run_id, agent_id=self.agent_id,
            bundle_sha256=self.provenance.get("bundle_sha256", ""),
            config_sha256=self.provenance.get("config_sha256", ""),
            git_commit=self.provenance.get("git_commit", ""),
            started_at=self.started_at, ended_at=_iso(self.clock()), outcome=self.outcome,
            budgets_used=(), capture_content=False, steps=tuple(self.steps)))

    def _step(self, **kw) -> None:
        """Add a step and write the record. Raises OSError if it cannot be written."""
        now = self.clock()
        self.steps.append(StepRecord(run_id=self.run_id, step=len(self.steps) + 1,
                                     ts_start=kw.pop("ts_start", now), ts_end=now, **kw))
        self._write_record()

    # ── one call ─────────────────────────────────────────────────────────────
    def call(self, name: str, args: dict | None) -> dict:
        """Decide one call and, if it may run, run it. Returns what the client sees."""
        args = args if isinstance(args, dict) else {}
        with self._lock:
            try:
                tool_id, operation = parse_tool_name(name)
            except ValueError:
                tool_id, operation = name, ""
            try:
                decision = evaluate(self.ap, tool_id, operation, args)
            except Exception as exc:                 # cannot decide: refuse
                return self._refuse(tool_id, operation, f"the call could not be decided "
                                    f"({type(exc).__name__})")
            try:
                self._step(kind="policy", tool_id=tool_id, operation=operation or None,
                           policy_effect=decision.effect, policy_ids=decision.policy_ids,
                           policy_reason=decision.reason,
                           outcome="denied" if decision.effect == "deny" else "ok")
            except OSError:
                return {"status": "refused", "reason": "the gateway cannot write its "
                        "record, so it runs nothing"}
            if decision.effect == "deny":
                return {"status": "denied", "tool": f"{tool_id}.{operation}",
                        "reason": decision.reason, "policies": list(decision.policy_ids)}
            approval = None
            if decision.effect == "require_approval":
                try:
                    found = self._approval(tool_id, operation, args, decision)
                except (OSError, TimeoutError, ValueError) as exc:
                    return self._refuse(tool_id, operation,
                                        f"the approvals file cannot be used ({exc})")
                if found["status"] != "approved":
                    return found["reply"]
                approval = found
            return self._run(tool_id, operation, args, decision.redact_classes, approval)

    def _refuse(self, tool_id: str, operation: str, why: str) -> dict:
        with contextlib.suppress(OSError):
            self._step(kind="policy", tool_id=tool_id or None, operation=operation or None,
                       policy_reason=why, outcome="refused")
        return {"status": "refused", "reason": why}

    def _approval(self, tool_id: str, operation: str, args: dict, decision) -> dict:
        """Find this exact call's approval, use it if it is approved, or ask for one."""
        d = digest(self.key, tool_id, operation, args)
        now = self.clock()
        with approvals.locked(self.root, self.file_id):
            data = approvals.read(self.root, self.file_id) or {
                "run_id": self.file_id, "agent_id": self.agent_id, "requests": []}
            reqs = data["requests"]
            for req in reversed(reqs):
                if req.get("digest") != d:
                    continue
                rid = f"{self.file_id}/{req['step']}"
                if req["status"] == "pending":
                    return {"status": "pending", "reply": self._waiting(req, rid)}
                if req["status"] == "approved":
                    signed = _parse(req.get("approved_at", ""))
                    if signed is None or now - signed > self.ttl:
                        req["status"] = "expired"
                        continue
                    req["status"] = "used"
                    req["used_at"] = _iso(now)
                    req["used_in"] = self.run_id
                    approvals.write(self.root, self.file_id, data)
                    self._step(kind="approval", tool_id=tool_id, operation=operation,
                               policy_effect="require_approval",
                               policy_ids=decision.policy_ids,
                               policy_reason=f"approved by {req.get('approved_by')}: {rid}")
                    return {"status": "approved", "request": req, "id": rid}
                if req["status"] == "rejected" and not req.get("used_at"):
                    req["used_at"] = _iso(now)
                    approvals.write(self.root, self.file_id, data)
                    self._step(kind="approval", tool_id=tool_id, operation=operation,
                               policy_effect="require_approval",
                               policy_ids=decision.policy_ids,
                               policy_reason=f"rejected by {req.get('approved_by')}: {rid}",
                               outcome="denied")
                    return {"status": "rejected", "reply": {
                        "status": "rejected", "request_id": rid,
                        "tool": f"{tool_id}.{operation}",
                        "reason": f"{req.get('approved_by')} rejected this call; calling "
                                  "again asks for a new approval"}}
            step = max((r["step"] for r in reqs), default=0) + 1
            req = {"step": step, "tool_id": tool_id, "operation": operation,
                   "policy_ids": list(decision.policy_ids),
                   "approvers": list(decision.approvers), "status": "pending",
                   "approved_by": "", "approved_at": "", "digest": d,
                   "requested_at": _iso(now), "requested_in": self.run_id,
                   "ttl_seconds": self.ttl, "used_at": "", "outcome": ""}
            reqs.append(req)
            approvals.write(self.root, self.file_id, data)
        rid = f"{self.file_id}/{step}"
        self._step(kind="approval", tool_id=tool_id, operation=operation,
                   policy_effect="require_approval", policy_ids=decision.policy_ids,
                   policy_reason=f"awaiting approval: {rid}")
        return {"status": "pending", "reply": self._waiting(req, rid)}

    def _waiting(self, req: dict, rid: str) -> dict:
        who = ", ".join(req.get("approvers") or []) or "a person"
        return {"status": "awaiting_approval", "request_id": rid,
                "tool": f"{req['tool_id']}.{req['operation']}", "approvers": req.get("approvers"),
                "reason": f"this call needs approval by {who}. It has not run. Once "
                          f"approved (keelspec approvals approve {self.file_id} "
                          f"{req['step']} --by NAME), make the same call again within "
                          f"{self.ttl}s; it then runs once"}

    def _settle(self, approval: dict | None, outcome: str) -> None:
        if approval is None:
            return
        try:
            with approvals.locked(self.root, self.file_id):
                data = approvals.read(self.root, self.file_id) or {"requests": []}
                for req in data["requests"]:
                    if req.get("step") == approval["request"]["step"]:
                        req["outcome"] = outcome
                approvals.write(self.root, self.file_id, data)
        except (OSError, TimeoutError, ValueError) as exc:
            print(f"keelspec gateway: cannot record the outcome of {approval['id']}: {exc}",
                  file=sys.stderr)

    def _run(self, tool_id: str, operation: str, args: dict, redact_classes,
             approval: dict | None) -> dict:
        tool = self.ap.tools[tool_id]
        limit = int(tool.get("max_result_bytes") or DEFAULT_MAX_RESULT_BYTES)
        name = f"{tool_id}.{operation}"
        t = self.clock()
        outcome = "ok"
        try:
            result = self.executor.call(tool, operation, args)
            result = redact(result, tool, operation, redact_classes)
            body: dict = {"status": "ok", "tool": name, "data": result}
            text = json.dumps(body, default=str)
            if len(text.encode()) > limit:
                outcome = "truncated"
                body = {"status": "ok", "tool": name, "truncated": True,
                        "data": text.encode()[:limit].decode("utf-8", "ignore")}
        except ToolError as exc:
            outcome, body = "error", {"status": "error", "tool": name, "reason": str(exc)}
        except TimeoutError:
            outcome = "timeout"
            body = {"status": "timeout", "tool": name, "reason": "the tool did not answer "
                    "in time; it may or may not have acted, and it is not retried"}
        self._settle(approval, {"ok": "ok", "truncated": "ok", "error": "error"}.get(
            outcome, "unknown"))
        try:
            self._step(kind="tool", ts_start=t, tool_id=tool_id, operation=operation,
                       outcome=outcome)
        except OSError as exc:
            print(f"keelspec gateway: cannot write the session record: {exc}",
                  file=sys.stderr)
        if approval is not None:
            body["approval"] = approval["id"]
        return body


# ── the MCP server ───────────────────────────────────────────────────────────
INSTRUCTIONS = ("Every call is decided by KeelSpec policies before it reaches a tool. A "
                "result's status is ok, denied, awaiting_approval, rejected, refused, "
                "error or timeout. awaiting_approval means the call has not run: once a "
                "person approves it, make exactly the same call again.")


def build_server(gw: Gateway):
    """The gateway as an MCP server (the SDK's low-level server, so each operation
    keeps the input schema its TOOL- file declares). There is no tool that approves
    or rejects."""
    import anyio
    import mcp.types as t
    from mcp.server.lowlevel import Server

    from .. import __version__

    listed = [t.Tool(name=x["name"], description=x["description"],
                     input_schema=x["input_schema"]) for x in gw.tools()]

    async def list_tools(ctx, params) -> t.ListToolsResult:
        return t.ListToolsResult(tools=listed)

    async def call_tool(ctx, params) -> t.CallToolResult:
        body = await anyio.to_thread.run_sync(gw.call, params.name, params.arguments or {})
        return t.CallToolResult(
            content=[t.TextContent(type="text", text=json.dumps(body, default=str))],
            structured_content=body, is_error=body.get("status") != "ok")

    return Server(f"keelspec-gateway-{gw.agent_id}", version=__version__,
                  instructions=INSTRUCTIONS, on_list_tools=list_tools,
                  on_call_tool=call_tool)


async def serve_stdio(gw: Gateway) -> None:
    from mcp.server.stdio import stdio_server
    server = build_server(gw)
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


def http_app(gw: Gateway, *, host: str, token: str | None):
    """The streamable HTTP app at ``/mcp``, behind a bearer token when one is set."""
    server = build_server(gw)
    inner = server.streamable_http_app(host=host)
    expected = (token or "").encode()

    async def app(scope, receive, send):
        if scope["type"] == "http" and expected:
            given = b""
            for k, v in scope.get("headers") or []:
                if k.lower() == b"authorization" and v[:7].lower() == b"bearer ":
                    given = v[7:].strip()
            if not hmac.compare_digest(given, expected):
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"application/json")]})
                await send({"type": "http.response.body",
                            "body": b'{"error": "missing or wrong bearer token"}'})
                return
        await inner(scope, receive, send)
    return app


def check_tokens(host: str, token: str | None, approver_token: str | None) -> None:
    """As for ``serve``: a caller token beyond loopback, and never the approver's."""
    from .serve import is_loopback
    if not is_loopback(host) and not token:
        raise GatewayRefused(f"listening on {host} needs KEELSPEC_GATEWAY_TOKEN; without "
                             "it anyone who can reach the port could call your tools")
    if token and approver_token and hmac.compare_digest(token.encode(),
                                                        approver_token.encode()):
        raise GatewayRefused("KEELSPEC_GATEWAY_TOKEN must differ from KEELSPEC_APPROVER_TOKEN: "
                             "whoever calls a tool must not be able to approve the call")
