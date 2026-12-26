"""Two-phase approval, as a file -- the same pattern as the disambiguation gate.

When a policy says ``require_approval``, the run writes
``.keelspec/approvals/<run_id>.json`` and stops in ``awaiting_approval``. A person
approves (``keelspec approvals approve <run_id> <step> --by NAME``) and the run is
resumed (``keelspec run --resume <run_id>``). The name is self-asserted, so commit
the file: the commit that fills in ``approved_by`` is the signature.

The file records which call is waiting -- tool, operation, the policies and roles --
but not the call's arguments: those stay in the run's resume state, beside the
conversation, and are deleted when the run ends. The one exception is the
**summary**: the arguments a TOOL- operation lists in ``approval_summary``, masked by
the agent's redact policies through the operation's ``input_fields`` tags, so the
person deciding can see which pet or how much. Only listed arguments are stored, and
the list is reviewed like any other change to the tool. The summary carries a keyed
digest (the same key as the gateway's call digests), and an approval is refused when
the summary no longer matches it, so an edited file cannot show one call and approve
another.

``keelspec gateway`` keeps its requests in the same files, one per agent
(``gateway-<agent>``), so the same commands and ``keelspec ui`` list and sign them.
Every change to a file is made under a lock file and written atomically, because a
gateway and a person signing can touch one file at the same time.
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
import subprocess
import time
from typing import Any

from ..agents import operations
from .redact import mask

LOCK_WAIT_SECONDS = 10.0
LOCK_STALE_SECONDS = 60.0
KEY_ENV = "KEELSPEC_GATEWAY_KEY"
SUMMARY_CUT = 80


# ── the key: call digests in the gateway, summary digests everywhere ─────────
def key_path(root: str | pathlib.Path) -> pathlib.Path:
    return pathlib.Path(root) / ".keelspec" / "gateway.key"


def load_key(root: str | pathlib.Path, *, create: bool = True) -> bytes | None:
    """``KEELSPEC_GATEWAY_KEY``, else ``.keelspec/gateway.key``, created on first use
    unless ``create`` is false (then None when there is no key)."""
    env = os.environ.get(KEY_ENV)
    if env:
        return env.encode()
    path = key_path(root)
    if not path.exists():
        if not create:
            return None
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(secrets.token_hex(32) + "\n")
        except FileExistsError:
            pass                                    # another process made it first
    return path.read_text(encoding="utf-8").strip().encode()


def key_file_exposed(root: str | pathlib.Path) -> bool:
    """Whether ``.keelspec/gateway.key`` sits in a git repository that does not ignore
    it, so a ``git add -A`` would commit it."""
    path = key_path(root)
    if os.environ.get(KEY_ENV) or not path.exists():
        return False
    try:
        proc = subprocess.run(["git", "check-ignore", "-q", str(path)], cwd=root,
                              capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 1                     # 0 ignored; 128 not a repository


# ── the summary an approver sees ─────────────────────────────────────────────
def summarize(tool: dict, operation: str, args: Any, redact_classes=()) -> dict | None:
    """What a person deciding this call may see, or None when the operation lists no
    ``approval_summary``. Only listed arguments carry a value; a listed argument whose
    ``input_fields`` class a redact policy covers is masked; a string is cut to
    ``SUMMARY_CUT`` characters; a value that is not a scalar is not shown."""
    op = operations(tool).get(operation) or {}
    listed = [str(a) for a in (op.get("approval_summary") or []) if isinstance(a, str)]
    if not listed:
        return None
    props = list(((op.get("input_schema") or {}).get("properties") or {}))
    tags = op.get("input_fields") if isinstance(op.get("input_fields"), dict) else {}
    args = args if isinstance(args, dict) else {}
    shown: dict[str, Any] = {}
    cut: list[str] = []
    absent: list[str] = []
    not_shown: list[str] = []
    for name in listed:
        if name not in args:
            absent.append(name)
            continue
        value = args[name]
        cls = tags.get(name)
        if cls and cls in redact_classes:
            shown[name] = mask(str(cls))
        elif isinstance(value, str):
            if len(value) > SUMMARY_CUT:
                value = value[:SUMMARY_CUT]
                cut.append(name)
            shown[name] = value
        elif value is None or isinstance(value, (bool, int, float)):
            shown[name] = value
        else:
            not_shown.append(name)
    not_shown += [p for p in props if p in args and p not in listed]
    out: dict[str, Any] = {"shown": shown}
    if cut:
        out["cut"] = cut
    if absent:
        out["absent"] = absent
    if not_shown:
        out["not_shown"] = not_shown
    others = len([a for a in args if a not in props and a not in listed])
    if others:
        out["other_args"] = others
    return out


def summary_digest(key: bytes, run_id: str, req: dict) -> str:
    """A keyed digest binding a summary to its request, so it cannot be edited or
    moved to another request without the key."""
    body = json.dumps([run_id, req.get("step"), req.get("tool_id"), req.get("operation"),
                       req.get("summary")], sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, default=str)
    return "hmac-sha256:" + hmac.new(key, body.encode(), hashlib.sha256).hexdigest()


def seal(key: bytes, run_id: str, req: dict, summary: dict | None) -> dict:
    """Attach a summary and its digest to a request (no-op without a summary)."""
    if summary is not None:
        req["summary"] = summary
        req["summary_digest"] = summary_digest(key, run_id, req)
    return req


def check_summary(root, run_id: str, req: dict) -> None:
    """Raise ValueError when a request's summary cannot be trusted."""
    if "summary" not in req and "summary_digest" not in req:
        return
    key = load_key(root, create=False)
    if key is None:
        raise ValueError(f"cannot check the summary of {run_id} step {req.get('step')}: "
                         f"there is no approvals key here. Set {KEY_ENV}, or keep "
                         f".keelspec/gateway.key, as the process that asked did")
    if not hmac.compare_digest(str(req.get("summary_digest", "")),
                               summary_digest(key, run_id, req)):
        raise ValueError(f"the summary of {run_id} step {req.get('step')} does not match "
                         f"the one written with the request: the file may have been "
                         f"edited, or the key differs. Not approved")


def summary_text(summary: dict | None) -> str:
    """One line for people: ``pet_id=P-1; not shown: adopter_name``."""
    if not summary:
        return ""
    parts = []
    for name, value in (summary.get("shown") or {}).items():
        text = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
        parts.append(f"{name}={text}" + (" (cut)" if name in (summary.get("cut") or []) else ""))
    parts += [f"{name} absent" for name in summary.get("absent") or []]
    line = ", ".join(parts) or "no listed argument was supplied"
    hidden = list(summary.get("not_shown") or [])
    if summary.get("other_args"):
        hidden.append(f"{summary['other_args']} undeclared")
    if hidden:
        line += f"; not shown: {', '.join(hidden)}"
    return line


def path(root: str | pathlib.Path, run_id: str) -> pathlib.Path:
    return pathlib.Path(root) / ".keelspec" / "approvals" / f"{run_id}.json"


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@contextlib.contextmanager
def locked(root, run_id: str):
    """Hold the lock on one approvals file. A lock older than LOCK_STALE_SECONDS was
    left by a process that died, and is taken over."""
    lock = path(root, run_id).with_suffix(".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > LOCK_STALE_SECONDS:
                    lock.unlink(missing_ok=True)
                    continue
            except OSError:
                continue
            if time.monotonic() > deadline:
                raise TimeoutError(f"{lock} is held by another process") from None
            time.sleep(0.02)
    try:
        yield
    finally:
        os.close(fd)
        lock.unlink(missing_ok=True)


def write(root, run_id: str, data: dict) -> pathlib.Path:
    """Replace one approvals file atomically. Call it holding ``locked``."""
    target = path(root, run_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, target)
    return target


def request(root, run_id: str, agent_id: str, step: int, tool_id: str, operation: str,
            policy_ids, approvers, summary: dict | None = None) -> pathlib.Path:
    key = load_key(root) if summary is not None else b""
    with locked(root, run_id):
        data = read(root, run_id) or {"run_id": run_id, "agent_id": agent_id, "requests": []}
        data["requests"].append(seal(key, run_id, {
            "step": step, "tool_id": tool_id, "operation": operation,
            "policy_ids": list(policy_ids), "approvers": list(approvers),
            "status": "pending", "approved_by": "", "approved_at": "",
        }, summary))
        return write(root, run_id, data)


def read(root, run_id: str) -> dict | None:
    target = path(root, run_id)
    if not target.exists():
        return None
    return json.loads(target.read_text(encoding="utf-8"))


def pending(root, run_id: str, step: int) -> dict | None:
    data = read(root, run_id) or {}
    return next((r for r in data.get("requests", []) if r["step"] == step), None)


def approve(root, run_id: str, step: int, by: str) -> dict:
    """Sign one pending request. Returns it; raises if there is nothing to sign."""
    return _decide(root, run_id, step, by, "approved")


def reject(root, run_id: str, step: int, by: str) -> dict:
    """Refuse one pending request. A workflow's human step then takes its
    ``rejected`` route; an agent run resumed after a rejection is denied the call."""
    return _decide(root, run_id, step, by, "rejected")


def _decide(root, run_id: str, step: int, by: str, status: str) -> dict:
    if not by.strip():
        raise ValueError(f"{'an approval' if status == 'approved' else 'a rejection'} "
                         f"needs a name (--by)")
    if read(root, run_id) is None:
        raise KeyError(f"no approval requests for run {run_id}")
    with locked(root, run_id):
        data = read(root, run_id) or {"requests": []}
        req = next((r for r in data["requests"] if r["step"] == step), None)
        if req is None:
            raise KeyError(f"run {run_id} has no approval request at step {step}")
        if req["status"] != "pending":
            raise ValueError(f"run {run_id} step {step} is already {req['status']}")
        if status == "approved":
            check_summary(root, run_id, req)
        req["status"] = status
        req["approved_by"] = by.strip()
        req["approved_at"] = now()
        write(root, run_id, data)
    return req


def all_requests(root) -> list[dict]:
    base = pathlib.Path(root) / ".keelspec" / "approvals"
    out = []
    for p in sorted(base.glob("*.json")):
        data = json.loads(p.read_text(encoding="utf-8"))
        out += [{"run_id": data["run_id"], "agent_id": data.get("agent_id"), **r}
                for r in data.get("requests", [])]
    return out
