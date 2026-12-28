"""Who approves a proposed change: a person, or for low-risk work the AI approver.

The line used to end every run the same way: a report, and a person decides. That
is right for a change to how money moves, and it is a queue nobody can keep up with
for a one-line copy fix. So a risk tier may say ``ai_approval: true``, and a change
at that tier can be signed off by an agent instead of a person -- but only when the
deterministic part says it is low risk, and the agent is only ever allowed to make
that narrower:

1. **The change review is code.** The diff is read from git, never from a builder's
   account of it. Escalation rules (dependency manifests, migrations,
   infrastructure, agent configuration, plus the project's own: auth, billing...)
   and a diff-size limit send it to a person, whatever the tier says.
2. **Eligibility is code.** The tier allows it, the run proposed the change, no
   question was left open, every critic answered and none refuted, every check
   passed, and the change review found nothing. Any "no" here routes to a person
   and the agent is never asked.
3. **Then the agent may say no.** The AI approver (ST-08b) reads the diff, the
   verdicts and the brief, defaults to refusing, and has no tools. Its "yes" is
   necessary for the AI route and never sufficient: the gate is never an agent.

KeelSpec still merges nothing. An AI-approved change is a branch and a record;
``keelspec merge-check`` re-derives every deterministic condition from the pull
request itself (so a hand-edited record buys nothing) and exits 0 only if the code
in the PR is exactly the code that was approved. Your CI can then turn on
auto-merge, and GitHub's merge queue re-runs the checks on the combined code. The
merge uses your repository's own token, in your CI, under your branch protection.
"""
from __future__ import annotations

import fnmatch
import json
import os
import pathlib
import re
import subprocess
from typing import Any

from .orchestration import APPROVAL_SCHEMA, BY_ID

# ── escalation rules ─────────────────────────────────────────────────────────
DEFAULT_RULES: tuple[dict, ...] = (
    {"name": "dependencies",
     "reason": "a dependency change is a supply-chain decision",
     "paths": ["package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml",
               "requirements*.txt", "requirements/**", "pyproject.toml", "poetry.lock",
               "uv.lock", "Pipfile", "Pipfile.lock", "setup.py", "setup.cfg", "go.mod",
               "go.sum", "Cargo.toml", "Cargo.lock", "Gemfile", "Gemfile.lock", "pom.xml",
               "build.gradle", "build.gradle.kts", "*.csproj", "composer.json",
               "composer.lock"]},
    {"name": "migrations",
     "reason": "a schema or data migration is hard to undo",
     "paths": ["**/migrations/**", "**/migrate/**", "**/alembic/**", "*.sql"]},
    {"name": "infrastructure",
     "reason": "infrastructure changes reach beyond this code",
     "paths": ["Dockerfile", "*.dockerfile", "docker-compose*.yml", "docker-compose*.yaml",
               "compose*.yml", "compose*.yaml", "*.tf", "*.tfvars", "**/terraform/**",
               "**/k8s/**", "**/helm/**", "Procfile"]},
    {"name": "agent-configuration",
     "reason": "changing an agent's instructions or permissions changes the line",
     "paths": [".claude/**", "CLAUDE.md", "AGENTS.md", ".cursor/**", ".mcp.json"]},
    {"name": "credentials",
     "reason": "files that usually hold secrets",
     "paths": [".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx"]},
    {"name": "ci",
     "reason": "changing the gate is not building",
     "paths": [".github/**", ".gitlab-ci.yml", ".circleci/**", "Jenkinsfile",
               "azure-pipelines.yml", "bitbucket-pipelines.yml", ".buildkite/**"]},
)


def _pattern(glob: str) -> re.Pattern:
    out, i = "", 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif glob.startswith("**", i):
            out, i = out + ".*", i + 2
        elif glob[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif glob[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(glob[i]), i + 1
    return re.compile(out + r"\Z")


def matches(path: str, glob: str) -> bool:
    """``*`` stays within a directory, ``**`` crosses them, and a pattern with no
    slash matches the file name anywhere (``package.json`` matches
    ``web/package.json``)."""
    path = path.replace("\\", "/")
    if "/" not in glob:
        return fnmatch.fnmatchcase(path.rsplit("/", 1)[-1], glob)
    return bool(_pattern(glob).match(path))


def rules(delivery: Any) -> list[dict]:
    """The escalation rules in force: the built-in ones (unless switched off) and
    the project's."""
    out = list(DEFAULT_RULES) if getattr(delivery, "escalate_defaults", True) else []
    for rule in getattr(delivery, "escalate", None) or []:
        out.append({"name": rule.name, "reason": rule.reason or "a project escalation rule",
                    "paths": list(rule.paths)})
    return out


# ── the measured change ──────────────────────────────────────────────────────
def _git(cwd: str | pathlib.Path, *args: str, check: bool = True,
         env: dict | None = None, input: str | None = None) -> str:
    proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env, input=input)
    if check and proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()[:400]}")
    return proc.stdout


def _numstat(cwd, a: str, b: str, exclude: str = "") -> dict[str, tuple[int, int]]:
    out: dict[str, tuple[int, int]] = {}
    for line in _git(cwd, "diff", "--numstat", "--no-renames", a, b).splitlines():
        parts = line.split("\t", 2)
        if len(parts) != 3 or (exclude and parts[2].startswith(exclude)):
            continue
        added = int(parts[0]) if parts[0].isdigit() else 0      # "-" for a binary file
        removed = int(parts[1]) if parts[1].isdigit() else 0
        out[parts[2]] = (added, removed)
    return out


def _blobs(cwd, tree: str, paths: list[str]) -> dict[str, str]:
    found = {}
    for i in range(0, len(paths), 200):
        for line in _git(cwd, "ls-tree", "-r", tree, "--", *paths[i:i + 200]).splitlines():
            meta, _, path = line.partition("\t")
            found[path] = meta.split()[2]
    return {p: found.get(p, "") for p in paths}          # "" for a deleted file


def measure(cwd: str | pathlib.Path, base_commit: str, base_tree: str, tree: str,
            prefix: str = "") -> dict:
    """The change between two trees, from git: every file with its blob and line
    counts. Paths are relative to the repository's top level; ``prefix`` is where
    the KeelSpec project sits inside it."""
    stats = _numstat(cwd, base_tree, tree)
    blobs = _blobs(cwd, tree, sorted(stats))
    files = {p: {"blob": blobs[p], "added": a, "removed": r} for p, (a, r) in stats.items()}
    return {"base_commit": base_commit, "tree": tree, "prefix": prefix, "files": files,
            "added": sum(a for a, _ in stats.values()),
            "removed": sum(r for _, r in stats.values())}


def review(change: dict, delivery: Any, protected: list[str] | tuple[str, ...] = ()) -> dict:
    """The deterministic change review: which escalation rules the diff hits, which
    protected paths it touches, and whether it is over the size limit."""
    prefix = change.get("prefix") or ""
    files = sorted(change.get("files") or {})

    def project_path(p: str) -> str:
        return p[len(prefix):] if prefix and p.startswith(prefix) else p

    escalations = []
    for rule in rules(delivery):
        hit = [f for f in files if any(matches(project_path(f), g) for g in rule["paths"])]
        if hit:
            escalations.append({"rule": rule["name"], "reason": rule["reason"], "files": hit})
    from .builders import _is_protected
    touched = [f for f in files if _is_protected(project_path(f), list(protected))]
    lines = int(change.get("added", 0)) + int(change.get("removed", 0))
    limit = int(getattr(delivery, "max_diff_lines", 300) or 300)
    return {"escalations": escalations, "protected": touched, "lines": lines,
            "max_diff_lines": limit, "files": len(files)}


# ── eligibility ──────────────────────────────────────────────────────────────
def eligibility(report: Any, tier: Any, change: dict | None, reviewed: dict | None) -> list[str]:
    """Why this change needs a person. An empty list means the AI approver may be
    asked. Every condition is deterministic."""
    why: list[str] = []
    if tier is None or not getattr(tier, "ai_approval", False):
        why.append("its risk tier does not allow AI approval"
                   + (f" ({tier.name})" if tier is not None else ""))
    if report.status != "proposed":
        why.append(f"the line did not propose it ({report.status})")
    if report.disambiguation:
        why.append(f"{len(report.disambiguation)} question(s) were left open")
    if not change or not change.get("files"):
        why.append("there is no measured change: AI approval needs a diff read from "
                   "git (an external builder, or --isolate)")
    abstained = [v.lens for v in report.verdicts if v.abstained]
    if abstained:
        why.append("critic(s) did not answer: " + ", ".join(abstained))
    # `waived` and `missing` are the highest tier's mutation default (FEAT-slop-signals):
    # a waiver has the team's reason, and missing does not block in this release.
    failed = [e["id"] for e in getattr(report, "evidence", None) or []
              if e.get("result") not in ("pass", "pending", "waived", "missing")]
    if failed:
        why.append("required evidence did not pass: " + ", ".join(failed))
    refuted = [f"{v.lens} ({v.severity})" for v in report.verdicts if v.refuted]
    if refuted:
        why.append("critic(s) found something, even if not blocking: " + ", ".join(refuted))
    if reviewed:
        for esc in reviewed["escalations"]:
            why.append(f"escalation rule '{esc['rule']}': {esc['reason']} "
                       f"({', '.join(esc['files'][:5])})")
        if reviewed["protected"]:
            why.append("it touches protected paths: " + ", ".join(reviewed["protected"]))
        if reviewed["lines"] > reviewed["max_diff_lines"]:
            why.append(f"{reviewed['lines']} changed lines is over the "
                       f"{reviewed['max_diff_lines']}-line limit")
    return why


# ── the AI approver ──────────────────────────────────────────────────────────
PATCH_IN_PROMPT = 12000


def ai_approve(runner: Any, feature: str, brief: str, report: Any, patch: str) -> dict:
    """Ask the AI approver. Anything but a clear, well-formed yes is a no."""
    verdicts = "\n".join(f"- {v.lens}: {v.severity} -- {v.reason}" for v in report.verdicts)
    station = BY_ID["ST-08b"]
    prompt = (
        f"You are the APPROVER for a change to '{feature}'. The deterministic gate has "
        f"already classed it as low risk; you decide whether it may merge WITHOUT a "
        f"person reviewing it. Approve only if you are convinced the diff does what the "
        f"acceptance criteria ask, nothing more, and that a reviewer would have nothing "
        f"to say. Anything surprising, any behaviour change outside the brief, any "
        f"weakened test, any doubt at all: approve=false, and say what a person should "
        f"look at. Refusing costs a few minutes of a reviewer's time; approving wrongly "
        f"ships a defect.\n\n"
        f"Verdicts from the critics:\n{verdicts or '(none)'}\n\n"
        f"The diff, read from git:\n{patch[:PATCH_IN_PROMPT]}"
        + (f"\n... ({len(patch) - PATCH_IN_PROMPT} more characters not shown: if you "
           f"need them to decide, refuse)" if len(patch) > PATCH_IN_PROMPT else "")
        + f"\n\nThe brief:\n{brief[:4000]}")
    try:
        data = runner.run(station, prompt, APPROVAL_SCHEMA)
    except Exception as exc:
        return {"station": station.id, "approve": False,
                "reasoning": f"the approver could not answer ({exc}); a person decides",
                "concerns": []}
    usage = data.pop("_usage", None) if isinstance(data, dict) else None
    out = {"station": station.id, "model": station.model,
           "approve": isinstance(data, dict) and data.get("approve") is True,
           "reasoning": str((data or {}).get("reasoning") or "(no reasoning returned)"),
           "concerns": [str(c) for c in (data or {}).get("concerns") or []]}
    if usage:
        out["_usage"] = usage
    return out


def decide(report: Any, tier: Any, change: dict | None, reviewed: dict | None, *,
           runner: Any = None, brief: str = "", patch: str = "") -> dict:
    """Route a proposed change: ``{"route": "ai"|"human", "reasons": [...], ...}``."""
    from .orchestration import _now
    why = eligibility(report, tier, change, reviewed)
    out: dict[str, Any] = {"route": "human", "reasons": why, "at": _now()}
    if why or runner is None:
        if not why:
            out["reasons"] = ["no approver runner was available"]
        return out
    verdict = ai_approve(runner, report.feature, brief, report, patch)
    usage = verdict.pop("_usage", None)
    if usage:
        report.usage.append({"station": "ST-08b", "phase": "Approve", **usage})
    out["approver"] = verdict
    if verdict["approve"]:
        out["route"] = "ai"
    else:
        out["reasons"] = ["the AI approver declined: " + verdict["reasoning"]]
    return out


# ── a branch for the change ──────────────────────────────────────────────────
def _identity_env() -> dict:
    env = dict(os.environ)
    for role in ("AUTHOR", "COMMITTER"):
        env.setdefault(f"GIT_{role}_NAME", "KeelSpec")
        env.setdefault(f"GIT_{role}_EMAIL", "keelspec@users.noreply.invalid")
    return env


def make_branch(top: str | pathlib.Path, change: dict, record_path: pathlib.Path,
                name: str, message: str) -> str:
    """Commit the approved tree, plus the run record, onto a new branch.

    No checkout and no hooks: ``commit-tree`` writes a commit object from the tree
    the builder produced, and ``branch`` points a name at it. Your working tree and
    current branch are untouched. Returns the branch name actually used.
    """
    top = pathlib.Path(top)
    gitdir = _git(top, "rev-parse", "--git-dir").strip()
    index = (top / gitdir / f"keelspec-index-{os.getpid()}-{id(change)}").resolve()
    try:
        env = {**os.environ, "GIT_INDEX_FILE": str(index)}
        _git(top, "read-tree", change["tree"], env=env)
        blob = _git(top, "hash-object", "-w", "--", str(record_path)).strip()
        rel = pathlib.Path(os.path.relpath(record_path.resolve(), top.resolve())).as_posix()
        _git(top, "update-index", "--add", "--cacheinfo", f"100644,{blob},{rel}", env=env)
        tree = _git(top, "write-tree", env=env).strip()
    finally:
        index.unlink(missing_ok=True)
    commit = _git(top, "commit-tree", tree, "-p", change["base_commit"], "-F", "-",
                  env=_identity_env(), input=message).strip()
    branch, n = name, 1
    while _git(top, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}",
               check=False).strip():
        n += 1
        branch = f"{name}-{n}"
    _git(top, "branch", branch, commit)
    return branch


# ── merge-check ──────────────────────────────────────────────────────────────
TRAILER = re.compile(r"^KeelSpec-Run:[ \t]*(\S+)[ \t]*$", re.MULTILINE)


def merge_check(config: Any, root: str | pathlib.Path, base: str, *,
                run: str | None = None, config_path: str = "product.config.yaml",
                plugin: str | None = None) -> tuple[bool, list[str], dict]:
    """May the pull request at ``HEAD`` merge without a person's review?

    Re-derives everything from the repository: the run named by the
    ``KeelSpec-Run:`` trailer must have been AI-approved, the files changed since
    the merge base must be exactly the files approved with exactly the same
    contents, the change must still pass the change review, and the feature's
    tier, read from the product at ``HEAD``, must still allow AI approval.
    Returns ``(ok, reasons, info)``; any reason means a person reviews it.
    """
    from . import engine, risk
    from .builders import protected_paths

    root = pathlib.Path(root).resolve()
    top = pathlib.Path(_git(root, "rev-parse", "--show-toplevel").strip()).resolve()
    prefix = os.path.relpath(root, top).replace("\\", "/")
    prefix = "" if prefix == "." else prefix.rstrip("/") + "/"
    try:
        mb = _git(top, "merge-base", base, "HEAD").strip()
    except RuntimeError as exc:
        return False, [f"cannot find the merge base with {base}: {exc}"], {}
    info: dict[str, Any] = {"base": base, "merge_base": mb}

    if run is None:
        found = TRAILER.findall(_git(top, "log", "--format=%B", f"{mb}..HEAD"))
        if not found:
            return False, ["no commit since the merge base names a run "
                           "(KeelSpec-Run: trailer)"], info
        run = found[0]                              # git log is newest first
    record_path = root / ".keelspec" / "runs" / f"{pathlib.Path(run).stem}.json"
    info["run"] = record_path.stem
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, [f"the run record {record_path.relative_to(root).as_posix()} is "
                       "not in this pull request"], info

    why: list[str] = []
    approval = record.get("approval") or {}
    if approval.get("route") != "ai" or not (approval.get("approver") or {}).get("approve"):
        why.append("the run was not AI-approved" +
                   (f": {'; '.join(approval.get('reasons') or [])}"
                    if approval.get("reasons") else ""))
    if record.get("status") != "proposed":
        why.append(f"the run did not propose this change ({record.get('status')})")
    approved = (record.get("change") or {}).get("files") or {}
    runs_prefix = f"{prefix}.keelspec/runs/"
    stats = _numstat(top, mb, "HEAD", exclude=runs_prefix)
    actual = _blobs(top, "HEAD", sorted(stats))
    if set(actual) != set(approved):
        extra = sorted(set(actual) - set(approved))
        missing = sorted(set(approved) - set(actual))
        why.append("the pull request does not change exactly the approved files"
                   + (f"; not approved: {', '.join(extra[:8])}" if extra else "")
                   + (f"; approved but absent: {', '.join(missing[:8])}" if missing else ""))
    else:
        moved = [p for p, blob in actual.items() if approved[p].get("blob") != blob]
        if moved:
            why.append("file(s) changed after approval: " + ", ".join(moved[:8]))

    change = {"prefix": prefix, "files": {p: {} for p in stats},
              "added": sum(a for a, _ in stats.values()),
              "removed": sum(r for _, r in stats.values())}
    reviewed = review(change, config.delivery,
                      protected_paths(config, config_path=config_path, plugin=plugin))
    info["review"] = reviewed
    for esc in reviewed["escalations"]:
        why.append(f"escalation rule '{esc['rule']}': {esc['reason']}")
    if reviewed["protected"]:
        why.append("it touches protected paths: " + ", ".join(reviewed["protected"][:8]))
    if reviewed["lines"] > reviewed["max_diff_lines"]:
        why.append(f"{reviewed['lines']} changed lines is over the "
                   f"{reviewed['max_diff_lines']}-line limit")

    try:
        bundle = engine.load(config, root)
    except Exception as exc:
        why.append(f"the product does not load at HEAD: {exc}")
        bundle = {}
    if bundle:
        assessment = risk.assess_artifact(config, bundle, str(record.get("feature")))
        info["tier"] = assessment.tier.name if assessment.tier else ""
        if assessment.tier is None or not assessment.tier.ai_approval:
            why.append(f"the feature's tier at HEAD ({info['tier'] or 'none'}) does not "
                       "allow AI approval")
        # Required evidence, judged again here on the pull request's own checkout: a
        # SARIF file an earlier CI step wrote, bound to HEAD, and every command re-run.
        from .gate_evidence import evaluate, required
        needed = required(config.delivery, assessment.tier)
        if needed:
            results = evaluate(needed, root, mode="ci", product_dir=config.product_dir,
                               base=base)
            info["evidence"] = [r.to_dict() for r in results]
            for r in results:
                if r.result != "pass":
                    why.append(f"required evidence '{r.id}' did not pass: {r.reason}")
    return not why, why, info
