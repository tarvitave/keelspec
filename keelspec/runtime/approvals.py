"""Two-phase approval, as a file -- the same pattern as the disambiguation gate.

When a policy says ``require_approval``, the run writes
``.keelspec/approvals/<run_id>.json`` and stops in ``awaiting_approval``. A person
approves (``keelspec approvals approve <run_id> <step> --by NAME``) and the run is
resumed (``keelspec run --resume <run_id>``). The name is self-asserted, so commit
the file: the commit that fills in ``approved_by`` is the signature.

The file records which call is waiting -- tool, operation, the policies and roles --
but not the call's arguments: those stay in the run's resume state, beside the
conversation, and are deleted when the run ends.

``keelspec gateway`` keeps its requests in the same files, one per agent
(``gateway-<agent>``), so the same commands and ``keelspec ui`` list and sign them.
Every change to a file is made under a lock file and written atomically, because a
gateway and a person signing can touch one file at the same time.
"""
from __future__ import annotations

import contextlib
import datetime
import json
import os
import pathlib
import time

LOCK_WAIT_SECONDS = 10.0
LOCK_STALE_SECONDS = 60.0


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
            policy_ids, approvers) -> pathlib.Path:
    with locked(root, run_id):
        data = read(root, run_id) or {"run_id": run_id, "agent_id": agent_id, "requests": []}
        data["requests"].append({
            "step": step, "tool_id": tool_id, "operation": operation,
            "policy_ids": list(policy_ids), "approvers": list(approvers),
            "status": "pending", "approved_by": "", "approved_at": "",
        })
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
