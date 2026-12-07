"""Several features down the line at once, with a ledger, paced to review capacity.

``keelspec orchestrate`` runs one feature. A team has a backlog. ``keelspec line``
takes several feature ids (or every feature in a given status) and runs each one in
its own git worktree, a few at a time, so two builders never edit the same files.

Two rules shape it:

- **One writer.** ``.keelspec/ledger.json`` says where every feature is: queued,
  running, held, blocked, proposed (and who must approve it), refuted,
  needs-human, error, reviewed. Only the supervisor writes it; builders and critics
  never see it.
- **Pace to review, not to compute.** A line that proposes faster than people can
  review builds a queue of unreviewed changes, and the review gets worse as the
  queue grows. ``delivery.review_capacity`` caps how many proposals can be waiting
  for a person (plus those still running). At the cap, new work is held, not
  started. AI-approved changes do not count against it: nobody has to review them.
"""
from __future__ import annotations

import concurrent.futures
import json
import pathlib
import threading
from collections.abc import Callable
from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ledger_path(root: str | pathlib.Path) -> pathlib.Path:
    return pathlib.Path(root) / ".keelspec" / "ledger.json"


def load(root: str | pathlib.Path) -> dict:
    try:
        data = json.loads(ledger_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict) or not isinstance(data.get("features"), dict):
        data = {"features": {}}
    return data


def awaiting_review(ledger: dict) -> list[str]:
    """Proposals waiting for a person: proposed, routed to a human, not yet reviewed."""
    return [f for f, e in ledger["features"].items()
            if e.get("status") == "proposed" and e.get("approval") != "ai"]


class Supervisor:
    """Runs features through ``run_one`` and is the only writer of the ledger.

    ``run_one(feature)`` returns ``(exit_code, result)`` where ``result`` is None or
    ``{"report", "saved", "branch"}``, the shape ``keelspec orchestrate`` produces.
    """

    def __init__(self, root: str | pathlib.Path,
                 run_one: Callable[[str], tuple[int, dict | None]], *,
                 parallel: int = 2, review_capacity: int | None = None,
                 log: Callable[[str], None] = print):
        self.root = pathlib.Path(root)
        self.run_one = run_one
        self.parallel = max(1, parallel)
        self.review_capacity = review_capacity
        self.log = log
        self._lock = threading.Lock()
        self.ledger = load(root)

    def _save(self) -> None:
        self.ledger["updated_at"] = _now()
        path = ledger_path(self.root)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.ledger, indent=2, sort_keys=True) + "\n",
                       encoding="utf-8", newline="\n")
        tmp.replace(path)

    def _set(self, feature: str, **fields) -> None:
        entry = self.ledger["features"].setdefault(feature, {})
        entry.update(fields)
        self._save()

    def _claim(self, feature: str) -> bool:
        """Start a feature if review capacity allows. Holds it otherwise."""
        with self._lock:
            if self.review_capacity is not None:
                running = [f for f, e in self.ledger["features"].items()
                           if e.get("status") == "running"]
                load_now = len(awaiting_review(self.ledger)) + len(running)
                if load_now >= self.review_capacity:
                    self._set(feature, status="held", finished_at=_now(),
                              note=f"review capacity reached ({load_now} of "
                                   f"{self.review_capacity} waiting or running); "
                                   "review some proposals, then run it again")
                    self.log(f"── [{feature}] held: review capacity reached")
                    return False
            self._set(feature, status="running", started_at=_now(), finished_at="",
                      note="", run="", branch="", approval="")
            return True

    def _one(self, feature: str) -> None:
        if not self._claim(feature):
            return
        try:
            code, result = self.run_one(feature)
        except Exception as exc:              # one feature failing must not stop the line
            with self._lock:
                self._set(feature, status="error", finished_at=_now(), note=str(exc)[:300])
            self.log(f"── [{feature}] error: {exc}")
            return
        with self._lock:
            if result is None:
                self._set(feature, status="error", finished_at=_now(),
                          note=f"the run did not start (exit {code})")
                return
            report = result["report"]
            approval = (report.approval or {}).get("route", "")
            self._set(feature, status=report.status, finished_at=_now(),
                      run=result["saved"].stem if result.get("saved") else "",
                      branch=result.get("branch") or "", approval=approval,
                      tier=(report.risk or {}).get("tier", ""),
                      note=(report.notes[-1] if report.notes else "")[:300])
        self.log(f"── [{feature}] {report.status}"
                 + (f", approval: {approval}" if approval else ""))

    def run(self, features: list[str]) -> dict:
        with self._lock:
            for f in features:
                self._set(f, status="queued", queued_at=_now())
        with concurrent.futures.ThreadPoolExecutor(max_workers=self.parallel) as pool:
            list(pool.map(self._one, features))
        return self.ledger

    def mark_reviewed(self, feature: str, by: str = "") -> bool:
        with self._lock:
            if feature not in self.ledger["features"]:
                return False
            self._set(feature, status="reviewed", reviewed_at=_now(), reviewed_by=by)
            return True


def render(ledger: dict) -> str:
    rows = sorted(ledger.get("features", {}).items())
    if not rows:
        return "the ledger is empty: run `keelspec line FEAT-a FEAT-b ...`\n"
    width = max(len(f) for f, _ in rows)
    out = []
    for feature, e in rows:
        status = e.get("status", "?")
        if status == "proposed":
            status += " (AI-approved)" if e.get("approval") == "ai" else " (needs review)"
        line = f"{feature.ljust(width)}  {status}"
        if e.get("branch"):
            line += f"  branch {e['branch']}"
        if e.get("note") and e.get("status") in ("held", "error", "blocked", "needs-human"):
            line += f"  -- {e['note']}"
        out.append(line)
    waiting = awaiting_review(ledger)
    out.append(f"\n{len(waiting)} proposal(s) waiting for a person.")
    return "\n".join(out) + "\n"
