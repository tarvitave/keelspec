"""Required evidence: results from tools a team already runs, required by risk tier.

``delivery.evidence`` names the sources; a tier lists the ones it needs in
``require_evidence`` (FEAT-external-gate-evidence). Two kinds:

- ``command`` runs a command where the change lives and passes on exit code 0. It
  is ``checks.full`` under its own name, required only where the tier says.
- ``sarif`` reads a SARIF 2.1.0 file, the format most code scanners write. It fails
  when a result reaches ``fail_on`` (``error``, ``warning`` or ``none``) or when the
  results at a level exceed ``max_results``. ``ignore_rules`` waives rules, each
  with a reason, and waived results count toward neither.

**The change being judged never supplies its own evidence**
(NFR-evidence-not-supplied-by-the-change):

- In the line, a ``sarif`` source with a ``command`` is produced by the line itself,
  after the change exists. A file already at ``path`` before that command runs was
  left by the builder, and is refused. The file is deleted once read, so it never
  joins the proposed diff. A ``sarif`` source with no ``command`` is read in CI, by
  ``keelspec merge-check``; the line records it as ``pending``, never as passed.
- In CI, a ``sarif`` file must not be tracked in git at HEAD (so the pull request
  cannot have committed it), must not sit under the product directory or
  ``.keelspec/``, and every run in it must name HEAD in ``versionControlProvenance``.
- Suppressions written inside the SARIF are ignored. A ``// nosemgrep`` comment is
  part of the change; the only waivers that count are the team's ``ignore_rules``.
- Missing evidence fails: a command that cannot start, a file that is absent or does
  not parse, a file with no runs.

Every result is bound to what it judged: a tree hash for anything run on the change,
the commit for a SARIF file read in CI. The record holds ids, results, counts, rule
ids and the team's own waiver reasons. It holds no finding message, file path or code
snippet from a tool (I-8).
"""
from __future__ import annotations

import dataclasses
import json
import os
import pathlib
import subprocess
import tempfile
from typing import Any

from .checks import run_check

KINDS = ("command", "sarif")
LEVELS = ("error", "warning", "note")
FAIL_ON = ("error", "warning", "none")
RANK = {"none": 0, "note": 1, "warning": 2, "error": 3}


# ── configuration problems (validate: PAC-090, PAC-091) ──────────────────────
def config_problems(delivery: Any) -> list[tuple[str, str, str]]:
    """``(code, message, field)`` for every problem in ``delivery.evidence`` and in
    the tiers' ``require_evidence``. Empty when there is nothing to say."""
    if delivery is None:
        return []
    out: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for i, src in enumerate(delivery.evidence):
        where = f"delivery.evidence[{i}]"
        if src.id in seen:
            out.append(("PAC-091", f"evidence source '{src.id}' is declared twice", where))
        seen.add(src.id)
        if src.kind not in KINDS:
            out.append(("PAC-091", f"evidence source '{src.id}' has kind '{src.kind}'; "
                        f"use one of: {', '.join(KINDS)}", f"{where}.kind"))
            continue
        if src.kind == "command" and not (src.command or "").strip():
            out.append(("PAC-091", f"evidence source '{src.id}' (command) has no command",
                        f"{where}.command"))
        if src.kind != "sarif":
            continue
        if not (src.path or "").strip():
            out.append(("PAC-091", f"evidence source '{src.id}' (sarif) has no path",
                        f"{where}.path"))
        if src.fail_on not in FAIL_ON:
            out.append(("PAC-091", f"evidence source '{src.id}' has fail_on "
                        f"'{src.fail_on}'; use one of: {', '.join(FAIL_ON)}",
                        f"{where}.fail_on"))
        for level, limit in (src.max_results or {}).items():
            if level not in LEVELS or isinstance(limit, bool) or not isinstance(limit, int) \
                    or limit < 0:
                out.append(("PAC-091", f"evidence source '{src.id}' has max_results "
                            f"{level}: {limit!r}; give a level ({', '.join(LEVELS)}) and a "
                            "whole number of results, 0 or more", f"{where}.max_results"))
        for rule, reason in (src.ignore_rules or {}).items():
            if not isinstance(reason, str) or not reason.strip():
                out.append(("PAC-091", f"evidence source '{src.id}' waives rule '{rule}' "
                            "with no reason; every waiver needs one",
                            f"{where}.ignore_rules"))
    for tier in delivery.tiers:
        for sid in tier.require_evidence:
            if sid not in seen:
                out.append(("PAC-090", f"risk tier '{tier.name}' requires evidence "
                            f"'{sid}', which delivery.evidence does not declare",
                            f"delivery.tiers[{tier.name}].require_evidence"))
    return out


def required(delivery: Any, tier: Any) -> list[Any]:
    """The sources a tier requires, in the order the tier lists them."""
    if delivery is None or tier is None:
        return []
    by_id = {s.id: s for s in delivery.evidence}
    return [by_id[sid] for sid in getattr(tier, "require_evidence", []) or [] if sid in by_id]


# ── results ──────────────────────────────────────────────────────────────────
@dataclasses.dataclass
class EvidenceResult:
    id: str
    kind: str
    result: str                    # pass | fail | pending
    reason: str                    # KeelSpec's own words, never a tool's output
    bound: dict = dataclasses.field(default_factory=dict)
    counts: dict = dataclasses.field(default_factory=dict)
    rules: dict = dataclasses.field(default_factory=dict)   # counted rule id -> results
    waived: list = dataclasses.field(default_factory=list)

    def to_dict(self) -> dict:
        out = dataclasses.asdict(self)
        return {k: v for k, v in out.items() if v not in ({}, [])}


def _git(cwd, *args: str, env: dict | None = None) -> str | None:
    try:
        proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                              env=env, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout.strip() if proc.returncode == 0 else None


def tree_hash(cwd: str | pathlib.Path) -> str | None:
    """The git tree of the working directory as it is now, tracked and untracked
    files alike (ignored files excluded), without touching the real index."""
    with tempfile.TemporaryDirectory(prefix="keelspec-tree-") as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": str(pathlib.Path(tmp) / "index")}
        if _git(cwd, "read-tree", "HEAD", env=env) is None:
            return None
        if _git(cwd, "add", "-A", ".", env=env) is None:
            return None
        return _git(cwd, "write-tree", env=env)


def _level(result: dict, rules: list) -> str:
    level = result.get("level")
    if level is None:
        idx = result.get("ruleIndex")
        if isinstance(idx, int) and 0 <= idx < len(rules) and isinstance(rules[idx], dict):
            level = ((rules[idx].get("defaultConfiguration") or {}).get("level"))
    return level if level in RANK else "warning"      # SARIF's own default


def read_sarif(data: Any, src: Any, head: str | None = None) -> EvidenceResult:
    """Judge parsed SARIF against a source's rule. ``head``, when given, is the commit
    every run must name in ``versionControlProvenance``."""
    res = EvidenceResult(src.id, "sarif", "fail", "", counts=dict.fromkeys(LEVELS, 0))
    runs = data.get("runs") if isinstance(data, dict) else None
    if not isinstance(runs, list) or not runs:
        res.reason = "the SARIF file has no runs"
        return res
    if head is not None:
        for run in runs:
            named = {str(v.get("revisionId")) for v in (run.get("versionControlProvenance") or [])
                     if isinstance(v, dict)}
            if head not in named:
                res.reason = (f"unbound: a run in the SARIF file does not name commit "
                              f"{head[:12]} in versionControlProvenance")
                return res
        res.bound = {"commit": head}
    ignore = dict(src.ignore_rules or {})
    waived: dict[str, int] = {}
    for run in runs:
        rules = ((run.get("tool") or {}).get("driver") or {}).get("rules") or []
        for r in run.get("results") or []:
            if not isinstance(r, dict) or r.get("kind", "fail") != "fail":
                continue
            rule = str(r.get("ruleId") or (r.get("rule") or {}).get("id") or "(no rule id)")
            if rule in ignore:
                waived[rule] = waived.get(rule, 0) + 1
                continue
            level = _level(r, rules)
            if level == "none":
                continue
            res.counts[level] += 1
            res.rules[rule] = res.rules.get(rule, 0) + 1
    res.waived = [{"rule": rule, "reason": str(ignore[rule]), "results": n}
                  for rule, n in sorted(waived.items())]
    over = []
    if src.fail_on != "none":
        hit = [lv for lv in LEVELS if RANK[lv] >= RANK[src.fail_on] and res.counts[lv]]
        if hit:
            over.append(", ".join(f"{res.counts[lv]} {lv}" for lv in hit) +
                        f" at or above fail_on {src.fail_on}")
    for level, limit in (src.max_results or {}).items():
        if level in res.counts and res.counts[level] > limit:
            over.append(f"{res.counts[level]} {level} over the limit of {limit}")
    if over:
        res.reason = "; ".join(over)
        return res
    res.result = "pass"
    res.reason = ", ".join(f"{res.counts[lv]} {lv}" for lv in LEVELS) + \
        (f"; {sum(w['results'] for w in res.waived)} waived" if res.waived else "")
    return res


def _inside(path: pathlib.Path, root: pathlib.Path) -> str | None:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


def _place_problem(rel: str | None, product_dir: str) -> str | None:
    if rel is None:
        return None
    pd = product_dir.strip("/").rstrip("/") + "/"
    if rel.startswith(pd) or rel.startswith(".keelspec/"):
        return f"{rel} is inside {pd if rel.startswith(pd) else '.keelspec/'}, which the " \
               "change can write"
    return None


def _command(src: Any, cwd: pathlib.Path) -> EvidenceResult:
    tree = tree_hash(cwd)
    run = run_check(f"evidence:{src.id}", src.command or "", cwd, timeout=src.timeout)
    res = EvidenceResult(src.id, "command", "pass" if run.ok else "fail",
                         f"exit {run.exit_code}" if run.exit_code is not None else
                         "did not finish (could not start, or timed out)",
                         bound={"tree": tree} if tree else {})
    if run.ok and not tree:
        res.result, res.reason = "fail", "unbound: the tree it ran on has no git hash"
    return res


def _produced_sarif(src: Any, cwd: pathlib.Path, product_dir: str) -> EvidenceResult:
    """A SARIF file the line (or merge-check) makes itself, after the change exists."""
    path = (cwd / src.path) if not pathlib.Path(src.path).is_absolute() else pathlib.Path(src.path)
    rel = _inside(path, cwd)
    problem = _place_problem(rel, product_dir)
    if problem:
        return EvidenceResult(src.id, "sarif", "fail", f"refused: {problem}")
    if path.exists():
        return EvidenceResult(src.id, "sarif", "fail",
                              f"refused: {src.path} existed before the scanner ran, so the "
                              "change may have supplied it")
    tree = tree_hash(cwd)
    run_check(f"evidence:{src.id}", src.command or "", cwd, timeout=src.timeout)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        return EvidenceResult(src.id, "sarif", "fail",
                              f"the scanner wrote no file at {src.path}")
    except ValueError:
        return EvidenceResult(src.id, "sarif", "fail", f"{src.path} is not valid JSON")
    finally:
        path.unlink(missing_ok=True)   # never part of the diff, never left for next time
    res = read_sarif(data, src)
    if not tree:
        res.result, res.reason = "fail", "unbound: the tree it ran on has no git hash"
    res.bound = {"tree": tree} if tree else {}
    return res


def _ci_sarif(src: Any, root: pathlib.Path, product_dir: str) -> EvidenceResult:
    """A SARIF file an earlier CI step wrote, read by merge-check."""
    path = (root / src.path) if not pathlib.Path(src.path).is_absolute() else pathlib.Path(src.path)
    rel = _inside(path, root)
    problem = _place_problem(rel, product_dir)
    if problem:
        return EvidenceResult(src.id, "sarif", "fail", f"refused: {problem}")
    if rel is not None and _git(root, "ls-files", "--error-unmatch", "--", rel) is not None:
        return EvidenceResult(src.id, "sarif", "fail",
                              f"refused: {rel} is committed in git, so the pull request "
                              "could have written it")
    head = _git(root, "rev-parse", "HEAD")
    if not head:
        return EvidenceResult(src.id, "sarif", "fail", "unbound: there is no git HEAD")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        return EvidenceResult(src.id, "sarif", "fail", f"no file at {src.path}")
    except ValueError:
        return EvidenceResult(src.id, "sarif", "fail", f"{src.path} is not valid JSON")
    return read_sarif(data, src, head=head)


def evaluate(sources: list[Any], cwd: str | pathlib.Path, *, mode: str,
             product_dir: str = "product") -> list[EvidenceResult]:
    """Every required source, judged where the change is. ``mode`` is ``line`` (the
    builder's worktree) or ``ci`` (merge-check, in the pull request's checkout)."""
    cwd = pathlib.Path(cwd)
    out = []
    for src in sources:
        if src.kind == "command":
            out.append(_command(src, cwd))
        elif src.kind == "sarif" and src.command:
            out.append(_produced_sarif(src, cwd, product_dir))
        elif src.kind == "sarif" and mode == "ci":
            out.append(_ci_sarif(src, cwd, product_dir))
        elif src.kind == "sarif":
            out.append(EvidenceResult(src.id, "sarif", "pending",
                                      "read in CI by keelspec merge-check"))
        else:
            out.append(EvidenceResult(src.id, str(src.kind), "fail",
                                      f"unknown kind '{src.kind}'"))
    return out


# ── the line ─────────────────────────────────────────────────────────────────
class LineEvidence:
    """The ``evidence`` Verify lens for one run. ``workdir`` is a callable because an
    external builder's worktree exists only once it has started."""

    def __init__(self, sources: list[Any], workdir, product_dir: str = "product"):
        self.sources = sources
        self.workdir = workdir
        self.product_dir = product_dir
        self.results: list[EvidenceResult] = []

    def lens(self) -> dict:
        cwd = self.workdir() if self.workdir is not None else None
        if cwd is None:
            self.results = [EvidenceResult(s.id, s.kind, "fail",
                                           "nowhere to run it: no worktree (use --isolate, "
                                           "an external builder, or --write)")
                            for s in self.sources]
        else:
            self.results = evaluate(self.sources, cwd, mode="line",
                                    product_dir=self.product_dir)
        failed = [r for r in self.results if r.result == "fail"]
        summary = "; ".join(f"{r.id} {r.result} ({r.reason})" for r in self.results)
        if not failed:
            return {"lens": "evidence", "refuted": False, "severity": "none",
                    "reason": f"required evidence: {summary}"}
        detail = []
        for r in failed:
            line = f"{r.id}: {r.reason}"
            if r.rules:
                top = sorted(r.rules.items(), key=lambda kv: -kv[1])[:10]
                line += " -- rules: " + ", ".join(f"{k} x{n}" for k, n in top)
            detail.append(line)
        return {"lens": "evidence", "refuted": True, "severity": "major",
                "reason": f"required evidence failed: {summary}",
                "failing_case": "\n".join(detail)}

    def to_list(self) -> list[dict]:
        return [r.to_dict() for r in self.results]
