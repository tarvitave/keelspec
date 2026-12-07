"""The project's own checks, run by the line against the change it is judging.

Three kinds, each a shell command the project declares in ``delivery.checks``:

- ``fast`` runs after every edit the built-in builder makes, and after every step an
  external builder takes. Its output goes straight back to the builder, so a broken
  import is fixed in the next turn rather than found by a critic three stations on.
- ``full`` runs before Verify, as a lens. A change whose checks fail is refuted, and
  the repair loop takes it back to the builder: the builder cannot finish while its
  checks fail, whatever it says about them.
- ``e2e`` runs the application. Its exit code is a lens like ``full``; its output and
  any files matching ``artifacts`` (screenshots, traces, reports) are copied next to
  the run record, with a sha256 each, as evidence of what the running app did.

The commands are the project's, in its own repository, run in the builder's
worktree, never in your working tree. A model never writes or chooses them.
"""
from __future__ import annotations

import dataclasses
import hashlib
import pathlib
import shutil
import subprocess
import time

TAIL = 4000          # characters of output kept from a check


@dataclasses.dataclass
class CheckResult:
    kind: str
    command: str
    ok: bool
    exit_code: int | None
    seconds: float
    output: str = ""

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


def run_check(kind: str, command: str, cwd: str | pathlib.Path, *,
              timeout: int = 900) -> CheckResult:
    """Run one check. A command that cannot start, or times out, has failed."""
    started = time.monotonic()
    try:
        proc = subprocess.run(command, shell=True, cwd=cwd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        out = ((exc.stdout or "") if isinstance(exc.stdout, str) else "")
        return CheckResult(kind, command, False, None, round(time.monotonic() - started, 2),
                           (out[-TAIL:] + f"\n(timed out after {timeout}s)").strip())
    except OSError as exc:
        return CheckResult(kind, command, False, None, round(time.monotonic() - started, 2),
                           f"could not run: {exc}")
    output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    return CheckResult(kind, command, proc.returncode == 0, proc.returncode,
                       round(time.monotonic() - started, 2), output[-TAIL:])


def as_verdict(result: CheckResult, lens: str = "") -> dict:
    """A check as a Verify verdict. A failing check blocks; it does not abstain."""
    lens = lens or result.kind
    if result.ok:
        return {"lens": lens, "refuted": False, "severity": "none",
                "reason": f"`{result.command}` passed in {result.seconds}s"}
    return {"lens": lens, "refuted": True, "severity": "major",
            "reason": f"`{result.command}` failed (exit {result.exit_code})",
            "failing_case": result.output[-1500:]}


def collect_artifacts(patterns: list[str], cwd: str | pathlib.Path,
                      dest: str | pathlib.Path, *, limit: int = 50,
                      max_bytes: int = 20_000_000) -> list[dict]:
    """Copy files an e2e run produced into ``dest``. Returns path, size and sha256
    for each, so the record can be checked against the files later."""
    cwd, dest = pathlib.Path(cwd), pathlib.Path(dest)
    out: list[dict] = []
    total = 0
    seen: set[pathlib.Path] = set()
    for pattern in patterns:
        for path in sorted(cwd.glob(pattern)):
            if not path.is_file() or path in seen or len(out) >= limit:
                continue
            size = path.stat().st_size
            if total + size > max_bytes:
                continue
            seen.add(path)
            rel = path.relative_to(cwd).as_posix()
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            total += size
            out.append({"path": rel, "kept_as": target.as_posix(), "bytes": size,
                        "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    return out


class LineChecks:
    """The checks for one run, bound to the directory the change lives in.

    ``workdir`` is a callable because an external builder's worktree only exists
    once the builder has started. Every result is kept, in order, for the report.
    """

    def __init__(self, checks, workdir, *, evidence_dir: pathlib.Path | None = None):
        self.checks = checks
        self.workdir = workdir
        self.evidence_dir = evidence_dir
        self.results: list[CheckResult] = []
        self.artifacts: list[dict] = []

    def _run(self, kind: str) -> CheckResult | None:
        command = getattr(self.checks, kind, None)
        if not command:
            return None
        cwd = self.workdir()
        if cwd is None:
            return None
        result = run_check(kind, command, cwd, timeout=self.checks.timeout)
        self.results.append(result)
        return result

    def fast(self) -> str:
        """Run the fast check; the text to hand back to the builder ('' if none)."""
        result = self._run("fast")
        if result is None:
            return ""
        if result.ok:
            return f"[fast check passed: {result.command}]"
        return (f"[fast check FAILED: {result.command} (exit {result.exit_code})]\n"
                f"{result.output[-1500:]}")

    def lenses(self) -> dict:
        """Deterministic Verify lenses for ``full`` and ``e2e``, where declared."""
        out = {}
        if self.checks.full:
            out["checks"] = lambda: as_verdict(self._run("full"), "checks")
        if self.checks.e2e:
            out["e2e"] = self._e2e
        return out

    def _e2e(self) -> dict:
        result = self._run("e2e")
        if self.checks.artifacts and self.evidence_dir is not None:
            cwd = self.workdir()
            if cwd is not None:
                self.artifacts = collect_artifacts(self.checks.artifacts, cwd,
                                                   self.evidence_dir)
        verdict = as_verdict(result)
        if self.artifacts:
            verdict["reason"] += f"; {len(self.artifacts)} artifact(s) kept as evidence"
        return verdict

    def to_dict(self) -> dict:
        return {"results": [r.to_dict() for r in self.results],
                "artifacts": self.artifacts}
