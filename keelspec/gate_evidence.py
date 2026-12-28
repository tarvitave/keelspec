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

A third kind, ``github_check``, reads a GitHub check run on the pull request's head
commit (FEAT-github-check-evidence). It counts only when the GitHub App the source
names by id wrote it: anyone with write access can create a check run under any name,
but only an installed app can write one as itself. Commit statuses are never read,
because a status does not record who wrote it. The GitHub Actions app needs the
team's written reason (``trust_actions_app``), because a pull request's own workflow
files run with a token that can write check runs as that app; every result accepted
that way carries the reason. In the line it is ``pending``: a change that has not
been pushed has no check runs.

A fourth kind, ``mutation``, reads a report in the open mutation-testing-report-schema
JSON (Stryker writes it; PIT and mutmut have converters) and passes when the mutation
score on the lines the change touched reaches ``min_score`` (FEAT-slop-signals). Only
mutants on changed lines count, so an old codebase is not failed for its history, and
a report with no mutants there passes and says so. Killed and timed-out mutants count
as caught; survived and uncovered ones as missed; the rest are not counted. It is
sourced like SARIF: with a ``command`` the line produces it after the change exists;
without one it is read in CI, from a file git does not track, and every file in the
report with mutants on changed lines must carry ``source`` equal to that file at HEAD,
because the schema has no commit field to bind to.
"""
from __future__ import annotations

import dataclasses
import json
import os
import pathlib
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .checks import run_check

KINDS = ("command", "sarif", "github_check", "mutation")
CAUGHT = ("Killed", "Timeout")
MISSED = ("Survived", "NoCoverage")
CONCLUSIONS = ("success", "neutral", "skipped")   # the only ones a source may accept
ACTIONS_APP_ID = 15368                            # the GitHub Actions app
POLL_SECONDS = 10.0                               # between reads of an unfinished run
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
        if src.kind == "github_check":
            out.extend(_check_problems(src, where))
            continue
        if src.kind == "mutation":
            if not (src.path or "").strip():
                out.append(("PAC-091", f"evidence source '{src.id}' (mutation) has no path",
                            f"{where}.path"))
            score = src.min_score
            if isinstance(score, bool) or not isinstance(score, (int, float)) or \
                    not 0 <= score <= 1:
                out.append(("PAC-091", f"evidence source '{src.id}' has min_score {score!r}; "
                            "give a number from 0 to 1", f"{where}.min_score"))
            continue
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


def _check_problems(src: Any, where: str) -> list[tuple[str, str, str]]:
    out = []
    if not isinstance(src.name, str) or not src.name.strip():
        out.append(("PAC-091", f"evidence source '{src.id}' (github_check) has no check "
                    "run name", f"{where}.name"))
    app = src.app_id
    if isinstance(app, bool) or not isinstance(app, int) or app <= 0:
        out.append(("PAC-091", f"evidence source '{src.id}' (github_check) has app_id "
                    f"{app!r}; give the numeric id of the GitHub App that writes the check "
                    "run (an id never changes; a slug does when the app is renamed)",
                    f"{where}.app_id"))
    accept = src.accept
    if not isinstance(accept, list) or not accept or \
            any(not isinstance(c, str) or c not in CONCLUSIONS for c in accept):
        out.append(("PAC-091", f"evidence source '{src.id}' has accept {accept!r}; list one "
                    f"or more of: {', '.join(CONCLUSIONS)}", f"{where}.accept"))
    if app == ACTIONS_APP_ID and not isinstance(app, bool) and \
            not (isinstance(src.trust_actions_app, str) and src.trust_actions_app.strip()):
        out.append(("PAC-092", f"evidence source '{src.id}' accepts check runs from the GitHub "
                    f"Actions app (id {ACTIONS_APP_ID}). A pull request's own workflow files "
                    "run with a token that can write check runs as that app, so the change "
                    "could supply this evidence itself (NFR-evidence-not-supplied-by-the-"
                    "change). Name the app that does the scan instead, or set "
                    "trust_actions_app to the reason a pull request cannot change those "
                    "workflows, such as the organisation ruleset that requires them",
                    f"{where}.trust_actions_app"))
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
    check: dict = dataclasses.field(default_factory=dict)   # github_check: run id, app, conclusion
    trust: dict = dataclasses.field(default_factory=dict)   # an opt-in the result rests on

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


# ── mutation ─────────────────────────────────────────────────────────────────
def _rel(name: str, root: pathlib.Path) -> str:
    """A report's file name as a path relative to the repository root."""
    name = name.replace("\\", "/")
    if pathlib.PurePosixPath(name).is_absolute() or pathlib.Path(name).is_absolute():
        inside = _inside(pathlib.Path(name), root)
        if inside is not None:
            return inside
    while name.startswith("./"):
        name = name[2:]
    return name


def read_mutation(data: Any, src: Any, changed: dict[str, set[int]], root: pathlib.Path,
                  head_source=None) -> EvidenceResult:
    """Judge a parsed mutation-testing report on the changed lines. ``head_source``,
    when given, returns a file's text at HEAD: each reported file with mutants on
    changed lines must match it (the CI binding)."""
    res = EvidenceResult(src.id, "mutation", "fail", "")
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, dict):
        res.reason = "the report has no files (expected mutation-testing-report-schema JSON)"
        return res
    caught = missed = other = 0
    for name, entry in files.items():
        if not isinstance(entry, dict):
            continue
        rel = _rel(str(name), root)
        lines = changed.get(rel)
        if not lines:
            continue
        hit = []
        for m in entry.get("mutants") or []:
            if not isinstance(m, dict):
                continue
            start = ((m.get("location") or {}).get("start") or {}).get("line")
            if isinstance(start, int) and start in lines:
                hit.append(str(m.get("status") or ""))
        if not hit:
            continue
        if head_source is not None:
            text = head_source(rel)
            source = entry.get("source")
            if not isinstance(source, str) or text is None or \
                    source.replace("\r\n", "\n").rstrip("\n") != text.replace("\r\n", "\n").rstrip("\n"):
                res.reason = (f"unbound: the report's source for {rel} is missing or is not "
                              "that file at HEAD")
                return res
        caught += sum(s in CAUGHT for s in hit)
        missed += sum(s in MISSED for s in hit)
        other += sum(s not in CAUGHT and s not in MISSED for s in hit)
    res.counts = {"killed": caught, "survived": missed, "not_counted": other}
    judged = caught + missed
    if not judged:
        res.result = "pass"
        res.reason = "no mutants on the changed lines"
        return res
    score = round(caught / judged, 3)
    res.counts["score"] = score
    if score >= float(src.min_score):
        res.result = "pass"
        res.reason = f"mutation score {score:.0%} on the changed lines ({caught} of " \
                     f"{judged} caught), at or above {float(src.min_score):.0%}"
    else:
        res.reason = f"mutation score {score:.0%} on the changed lines ({caught} of " \
                     f"{judged} caught), below {float(src.min_score):.0%}"
    return res


def _load_json(path: pathlib.Path, src: Any, kind: str, missing: str) -> tuple[Any, EvidenceResult | None]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except OSError:
        return None, EvidenceResult(src.id, kind, "fail", missing)
    except ValueError:
        return None, EvidenceResult(src.id, kind, "fail", f"{src.path} is not valid JSON")


def _produced_mutation(src: Any, cwd: pathlib.Path, product_dir: str) -> EvidenceResult:
    """A report the line makes itself, after the change exists."""
    from .slop import changed_lines
    path = (cwd / src.path) if not pathlib.Path(src.path).is_absolute() else pathlib.Path(src.path)
    problem = _place_problem(_inside(path, cwd), product_dir)
    if problem:
        return EvidenceResult(src.id, "mutation", "fail", f"refused: {problem}")
    if path.exists():
        return EvidenceResult(src.id, "mutation", "fail",
                              f"refused: {src.path} existed before the mutation tool ran, so "
                              "the change may have supplied it")
    tree = tree_hash(cwd)
    changed = changed_lines(cwd)
    run_check(f"evidence:{src.id}", src.command or "", cwd, timeout=src.timeout)
    try:
        data, err = _load_json(path, src, "mutation",
                               f"the mutation tool wrote no report at {src.path}")
    finally:
        path.unlink(missing_ok=True)
    if err:
        return err
    if not tree or changed is None:
        return EvidenceResult(src.id, "mutation", "fail",
                              "unbound: the tree it ran on has no git hash")
    res = read_mutation(data, src, changed, cwd)
    res.bound = {"tree": tree}
    return res


def _ci_mutation(src: Any, root: pathlib.Path, product_dir: str,
                 base: str | None) -> EvidenceResult:
    """A report an earlier CI step wrote, read by merge-check."""
    from .slop import changed_lines
    path = (root / src.path) if not pathlib.Path(src.path).is_absolute() else pathlib.Path(src.path)
    rel = _inside(path, root)
    problem = _place_problem(rel, product_dir)
    if problem:
        return EvidenceResult(src.id, "mutation", "fail", f"refused: {problem}")
    if rel is not None and _git(root, "ls-files", "--error-unmatch", "--", rel) is not None:
        return EvidenceResult(src.id, "mutation", "fail",
                              f"refused: {rel} is committed in git, so the pull request "
                              "could have written it")
    head = _git(root, "rev-parse", "HEAD")
    if not head:
        return EvidenceResult(src.id, "mutation", "fail", "unbound: there is no git HEAD")
    if not base:
        return EvidenceResult(src.id, "mutation", "fail",
                              "no base branch to find the changed lines against")
    changed = changed_lines(root, base, committed=True)
    if changed is None:
        return EvidenceResult(src.id, "mutation", "fail",
                              f"no merge base with {base} to find the changed lines")
    data, err = _load_json(path, src, "mutation", f"no file at {src.path}")
    if err:
        return err

    def at_head(name: str) -> str | None:
        try:
            proc = subprocess.run(["git", "show", f"{head}:{name}"], cwd=root,
                                  capture_output=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return proc.stdout.decode("utf-8", errors="replace") if proc.returncode == 0 else None

    res = read_mutation(data, src, changed, root, head_source=at_head)
    if res.result == "pass" or not res.reason.startswith("unbound"):
        res.bound = {"commit": head}
    return res


# ── github_check ─────────────────────────────────────────────────────────────
class _ApiError(Exception):
    """A failure to read check runs, in KeelSpec's own words (never the response)."""


def _trust(src: Any) -> dict:
    if src.app_id == ACTIONS_APP_ID and (src.trust_actions_app or "").strip():
        return {"actions_app": src.trust_actions_app.strip()}
    return {}


def pr_head(root: str | pathlib.Path) -> str | None:
    """The pull request's head commit: from the ``pull_request`` event payload when
    there is one, else ``HEAD``. Not the merge commit ``actions/checkout`` makes."""
    event = os.environ.get("GITHUB_EVENT_PATH")
    if event:
        try:
            data = json.loads(pathlib.Path(event).read_text(encoding="utf-8"))
            sha = ((data.get("pull_request") or {}).get("head") or {}).get("sha")
            if isinstance(sha, str) and sha:
                return sha
        except (OSError, ValueError, AttributeError):
            pass
    return _git(root, "rev-parse", "HEAD")


def _get(url: str, token: str) -> tuple[Any, dict]:
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json", "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "keelspec"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8")), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        headers = dict(exc.headers or {})
        if exc.code == 429 or (exc.code == 403 and
                               str(headers.get("X-RateLimit-Remaining", "")) == "0"):
            raise _ApiError(f"rate limited by the GitHub API (HTTP {exc.code})") from None
        raise _ApiError(f"the GitHub API refused the request (HTTP {exc.code}); the token "
                        "needs checks: read on this repository") from None
    except (urllib.error.URLError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise _ApiError(f"network error reaching the GitHub API: "
                        f"{type(reason).__name__}") from None
    except ValueError:
        raise _ApiError("the GitHub API answered with something that is not JSON") from None


def _check_runs(api: str, repo: str, sha: str, name: str, token: str) -> list[dict]:
    """Every check run with ``name`` on ``sha``, all pages, every app."""
    runs: list[dict] = []
    for page in range(1, 51):                       # 5,000 runs is far past any real commit
        query = urllib.parse.urlencode({"check_name": name, "filter": "all",
                                        "per_page": 100, "page": page})
        data, _ = _get(f"{api}/repos/{repo}/commits/{sha}/check-runs?{query}", token)
        batch = data.get("check_runs") if isinstance(data, dict) else None
        if not isinstance(batch, list):
            raise _ApiError("the GitHub API answered without a list of check runs")
        runs.extend(r for r in batch if isinstance(r, dict))
        total = data.get("total_count")
        if len(batch) < 100 or (isinstance(total, int) and len(runs) >= total):
            break
    return [r for r in runs if r.get("name") == name]


def _github_check(src: Any, root: pathlib.Path, *, sleep=time.sleep,
                  clock=time.monotonic) -> EvidenceResult:
    res = EvidenceResult(src.id, "github_check", "fail", "", trust=_trust(src))
    token = os.environ.get(src.token_env or "GITHUB_TOKEN") or ""
    repo = os.environ.get("GITHUB_REPOSITORY") or ""
    api = (os.environ.get("GITHUB_API_URL") or "https://api.github.com").rstrip("/")
    sha = pr_head(root)
    if not sha:
        res.reason = "unbound: there is no pull request head commit and no git HEAD"
        return res
    res.bound = {"commit": sha}
    if not token:
        res.reason = f"no token: {src.token_env} is not set (it needs checks: read)"
        return res
    if "/" not in repo:
        res.reason = "no repository: GITHUB_REPOSITORY is not set to owner/name"
        return res
    if not api.startswith(("https://", "http://")):
        res.reason = "GITHUB_API_URL is not an http(s) address"
        return res
    deadline = clock() + max(0, int(src.timeout or 0))
    while True:
        try:
            runs = _check_runs(api, repo, sha, str(src.name), token)
        except _ApiError as exc:
            res.reason = str(exc)
            return res
        ours = [r for r in runs if (r.get("app") or {}).get("id") == src.app_id]
        others = len(runs) - len(ours)
        unfinished = [r for r in ours if r.get("status") != "completed"]
        if ours and not unfinished:
            break
        if clock() >= deadline:
            seen = (f"; {others} check run(s) named '{src.name}' from other apps were seen "
                    "and ignored" if others else "")
            if not ours:
                res.reason = (f"no check run named '{src.name}' from app {src.app_id} on "
                              f"commit {sha[:12]} within {src.timeout}s{seen}")
            else:
                res.reason = (f"the check run '{src.name}' from app {src.app_id} did not "
                              f"complete within {src.timeout}s{seen}")
            return res
        sleep(POLL_SECONDS)
    latest = max(ours, key=lambda r: (str(r.get("completed_at") or ""), int(r.get("id") or 0)))
    app = latest.get("app") or {}
    conclusion = str(latest.get("conclusion") or "")
    res.check = {"id": latest.get("id"), "app_id": app.get("id"),
                 "app_slug": str(app.get("slug") or ""), "conclusion": conclusion}
    seen = (f"; {others} same-name check run(s) from other apps ignored" if others else "")
    if conclusion in (src.accept or []):
        res.result = "pass"
        res.reason = f"{conclusion} (check run {latest.get('id')} by " \
                     f"{app.get('slug') or app.get('id')}){seen}"
    else:
        res.reason = (f"conclusion {conclusion or 'none'} is not in accept "
                      f"[{', '.join(src.accept or [])}] (check run {latest.get('id')} by "
                      f"{app.get('slug') or app.get('id')}){seen}")
    return res


def evaluate(sources: list[Any], cwd: str | pathlib.Path, *, mode: str,
             product_dir: str = "product", base: str | None = None) -> list[EvidenceResult]:
    """Every required source, judged where the change is. ``mode`` is ``line`` (the
    builder's worktree) or ``ci`` (merge-check, in the pull request's checkout).
    ``base`` is the branch a ``mutation`` source finds the changed lines against in CI."""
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
        elif src.kind == "mutation" and src.command and mode == "line":
            out.append(_produced_mutation(src, cwd, product_dir))
        elif src.kind == "mutation" and mode == "ci":
            out.append(_ci_mutation(src, cwd, product_dir, base))
        elif src.kind == "mutation":
            out.append(EvidenceResult(src.id, "mutation", "pending",
                                      "read in CI by keelspec merge-check"))
        elif src.kind == "github_check" and mode == "ci":
            out.append(_github_check(src, cwd))
        elif src.kind == "github_check":
            out.append(EvidenceResult(src.id, "github_check", "pending",
                                      "a GitHub check run, read in CI by keelspec "
                                      "merge-check once the change is pushed",
                                      trust=_trust(src)))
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
