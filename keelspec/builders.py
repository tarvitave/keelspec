"""Bring-your-own builder: run ST-04 Develop through an external coding agent.

KeelSpec's own Develop station (`keelspec.coding`) is a small agent whose safety comes
from its tools: list, read and write beneath one root, with no shell and no network.
Claude Code and Codex are much more capable, and they bring their own tools, so that
guarantee cannot hold for them. Here the guarantee moves from *what the agent can do*
to *what diff the line accepts*:

1. The agent works in a throwaway git worktree, checked out at ``HEAD``, never in
   your working tree.
2. After each step, the worktree is snapshotted as a git tree object. What changed is
   read from git, never from the agent's own account of what it did.
3. A step whose diff touches a **protected path** (the product directory, the
   committed bundle, the config, the plugin, ``.keelspec/`` or CI configuration) is
   rolled back and fails. The thing being judged does not get to edit the spec it is
   judged against, or the gate that judges it.

Credentials are never handled here. Each adapter runs the agent's own CLI, which
authenticates however it is already configured: a personal login on a laptop, or an
API key in CI. The run record names the builder, so an auditor can tell which agent
wrote the change.

Every other station is delegated to ``fallback`` unchanged, so Test, the critics and
Triage judge an external builder exactly as they judge the built-in one.
"""
from __future__ import annotations

import dataclasses
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import threading
from typing import Any

from .orchestration import CLEAN_SCHEMA, Station

DEFAULT_TIMEOUT = 30 * 60        # seconds per step; a long build is fine, a hung one is not
DIFF_IN_SUMMARY = 6000           # characters of unified diff handed to the reviewers

# CI configuration an agent must never edit: changing the gate is not building.
CI_PATHS = (".github/", ".gitlab-ci.yml", ".circleci/", "Jenkinsfile",
            "azure-pipelines.yml", "bitbucket-pipelines.yml", ".buildkite/")

INSTRUCTIONS = """\
You are the Develop station on a governed, agent-built lifecycle (KeelSpec).
Work only inside the current directory, which is a scratch git worktree.

Do not edit: {protected}. Those are the product specification, its compiled bundle,
the gate's configuration and CI. A change that touches any of them is rejected and
rolled back automatically.

Do not commit, push, open pull requests or run git commands that rewrite history.
You cannot merge. A separate station tests your work, five critics try to refute it,
a deterministic gate judges it, and a person decides.

When you are done, end your reply with one JSON object and nothing after it:
{example}

The task:

"""

DEVELOP_EXAMPLE = '{"diff_summary": "what you changed and why", "self_notes": "anything a reviewer should know"}'
CLEAN_EXAMPLE = ('{"simplifications": ["..."], "behaviour_preserved": true, '
                 '"notes": "say false if any simplification could change behaviour"}')


# `keelspec line` runs several builders at once. Adding and removing worktrees edits
# shared metadata under .git/worktrees, so those two operations take turns.
_WORKTREE_LOCK = threading.Lock()


class BuilderError(RuntimeError):
    """The external builder could not produce an acceptable change."""


class ProtectedPathTouched(BuilderError):
    """The builder edited something it is judged against. The step was rolled back."""


@dataclasses.dataclass
class StepDiff:
    files: list[str]
    stat: str
    patch: str


def _git(cwd: pathlib.Path, *args: str, check: bool = True, input: str | None = None) -> str:
    proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", input=input)
    if check and proc.returncode != 0:
        raise BuilderError(f"git {' '.join(args)} failed: {proc.stderr.strip()[:400]}")
    return proc.stdout


def protected_paths(config: Any = None, *, config_path: str | None = None,
                    plugin: str | None = None) -> list[str]:
    """Repo-relative paths an external builder must not touch, from the project config."""
    paths = [".keelspec/", *CI_PATHS]
    if config is not None:
        paths.append(str(config.product_dir).strip("/").replace("\\", "/") + "/")
        paths.append(str(config.output).replace("\\", "/"))
    for extra in (config_path, plugin):
        if extra:
            paths.append(str(extra).replace("\\", "/"))
    return sorted(set(paths))


def _is_protected(path: str, protected: list[str]) -> bool:
    path = path.replace("\\", "/")
    for p in protected:
        if p.endswith("/"):
            if path.startswith(p) or path == p.rstrip("/"):
                return True
        elif path == p:
            return True
    return False


def _last_json_object(text: str) -> dict:
    """The final JSON object in an agent's reply, or {} if there is none."""
    end = text.rfind("}")
    while end != -1:
        start = text.rfind("{", 0, end)
        while start != -1:
            try:
                value = json.loads(text[start:end + 1])
                if isinstance(value, dict):
                    return value
            except ValueError:
                pass
            start = text.rfind("{", 0, start)
        end = text.rfind("}", 0, end)
    return {}


class Worktree:
    """A detached git worktree at HEAD, with tree-object snapshots per step.

    Snapshots are tree objects (``git write-tree``), not commits: nothing is added to
    any branch, no commit hooks run, and rolling back is ``read-tree --reset -u``.
    """

    def __init__(self, repo: str | pathlib.Path):
        self.repo = pathlib.Path(repo).resolve()
        top = _git(self.repo, "rev-parse", "--show-toplevel", check=False).strip()
        if not top:
            raise BuilderError(f"{self.repo} is not inside a git repository; an external "
                               "builder needs one to isolate and measure its work")
        self.top = pathlib.Path(top).resolve()
        # The project root may be a subdirectory of the repository.
        self.prefix = os.path.relpath(self.repo, self.top).replace("\\", "/")
        self.prefix = "" if self.prefix == "." else self.prefix.rstrip("/") + "/"
        self.base_commit = _git(self.top, "rev-parse", "HEAD").strip()
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix="keelspec-build-"))
        with _WORKTREE_LOCK:
            _git(self.top, "worktree", "add", "--detach", str(self.dir), self.base_commit)
        self.base_tree = self.tree = self.previous = self._snapshot()

    @property
    def project_dir(self) -> pathlib.Path:
        return self.dir / self.prefix if self.prefix else self.dir

    def _snapshot(self) -> str:
        _git(self.dir, "add", "-A")
        return _git(self.dir, "write-tree").strip()

    def _relative(self, path: str) -> str:
        return path[len(self.prefix):] if self.prefix and path.startswith(self.prefix) else path

    def diff(self, a: str, b: str) -> StepDiff:
        names = _git(self.dir, "diff", "--name-only", "--no-renames", a, b).split()
        stat = _git(self.dir, "diff", "--stat", a, b).strip()
        patch = _git(self.dir, "diff", "--binary", a, b)
        return StepDiff([self._relative(n) for n in names], stat, patch)

    def step(self, protected: list[str]) -> StepDiff:
        """Snapshot after a step. Roll back and raise if a protected path moved."""
        new = self._snapshot()
        change = self.diff(self.tree, new)
        hit = [f for f in change.files if _is_protected(f, protected)]
        if hit:
            self.rollback()
            raise ProtectedPathTouched(
                "the builder edited protected path(s) " + ", ".join(sorted(hit))
                + "; the step was rolled back")
        self.previous, self.tree = self.tree, new
        return change

    def revert_last(self) -> None:
        """Undo the last accepted step, e.g. a Clean that would not vouch for itself."""
        self.tree = self.previous
        self.rollback()

    def rollback(self) -> None:
        """Restore the worktree to the last accepted snapshot."""
        _git(self.dir, "read-tree", "--reset", "-u", self.tree)
        _git(self.dir, "clean", "-fdq")

    def total(self) -> StepDiff:
        return self.diff(self.base_tree, self.tree)

    def remove(self) -> None:
        with _WORKTREE_LOCK:
            _git(self.top, "worktree", "remove", "--force", str(self.dir), check=False)
        shutil.rmtree(self.dir, ignore_errors=True)


class ExternalBuilder:
    """Runs ST-04 (Develop and Repair) and ST-04b (Clean) through an external agent.

    Subclasses say how to invoke the agent; this class owns isolation, accounting and
    the protected-path rule. Use it as the orchestrator's runner.
    """

    name = "external"
    vendor = "unknown"

    def __init__(self, root: str | pathlib.Path = ".", *, fallback: Any,
                 protected: list[str] | None = None,
                 command: list[str] | None = None,
                 timeout: float = DEFAULT_TIMEOUT):
        self.root = pathlib.Path(root).resolve()
        self.fallback = fallback
        self.protected = list(protected if protected is not None else protected_paths())
        self.command = command
        self.timeout = timeout
        self.worktree: Worktree | None = None
        self.version = ""
        self.steps: list[dict] = []
        # Called after every accepted step with no arguments; returns text for the
        # reviewers (the project's fast check), or "".
        self.after_step: Any = None

    # ── what a subclass provides ─────────────────────────────────────────────
    def executable(self) -> list[str]:
        raise NotImplementedError

    def invoke(self, prompt: str, cwd: pathlib.Path) -> tuple[str, dict]:
        """Run the agent once. Return its final text and any usage it reports."""
        raise NotImplementedError

    def probe_version(self) -> str:
        try:
            proc = subprocess.run([*self.executable(), "--version"], capture_output=True,
                                  text=True, timeout=30, encoding="utf-8", errors="replace")
            return proc.stdout.strip().splitlines()[0] if proc.stdout.strip() else ""
        except (OSError, subprocess.SubprocessError, IndexError):
            return ""

    # ── shared machinery ─────────────────────────────────────────────────────
    def _run_process(self, args: list[str], prompt: str, cwd: pathlib.Path) -> str:
        try:
            proc = subprocess.run(args, cwd=cwd, input=prompt, capture_output=True,
                                  text=True, timeout=self.timeout,
                                  encoding="utf-8", errors="replace")
        except FileNotFoundError as exc:
            raise BuilderError(f"{self.name}: cannot run {args[0]!r} ({exc})") from exc
        except subprocess.TimeoutExpired as exc:
            raise BuilderError(f"{self.name}: no result within {int(self.timeout)}s") from exc
        if proc.returncode != 0:
            raise BuilderError(f"{self.name} exited {proc.returncode}: "
                               f"{(proc.stderr or proc.stdout).strip()[:600]}")
        return proc.stdout

    def _ensure_worktree(self) -> Worktree:
        if self.worktree is None:
            self.worktree = Worktree(self.root)
            self.version = self.probe_version()
        return self.worktree

    def describe(self) -> dict:
        """Who built the change, for the run record."""
        wt = self.worktree
        return {
            "name": self.name,
            "vendor": self.vendor,
            "version": self.version,
            "base_commit": wt.base_commit if wt else "",
            "tree": wt.tree if wt else "",
            "protected": self.protected,
            "steps": self.steps,
        }

    def run(self, station: Station, prompt: str, schema: dict | None = None) -> dict:
        if station.id not in ("ST-04", "ST-04b"):
            return self.fallback.run(station, prompt, schema)

        wt = self._ensure_worktree()
        cleaning = station.id == "ST-04b" or schema is CLEAN_SCHEMA
        framed = INSTRUCTIONS.format(
            protected=", ".join(self.protected),
            example=CLEAN_EXAMPLE if cleaning else DEVELOP_EXAMPLE) + prompt

        text, usage = self.invoke(framed, wt.project_dir)
        claim = _last_json_object(text)
        change = wt.step(self.protected)          # raises, after rolling back, on a violation
        self.steps.append({"station": station.id, "files": change.files, "usage": usage})
        tagged = {"model": self.name, **usage}     # lifted onto the run's usage by _step
        checked = self.after_step() if self.after_step and change.files else ""
        if checked:
            self.steps[-1]["fast_check"] = checked.splitlines()[0]

        if cleaning:
            preserved = claim.get("behaviour_preserved") is True
            if not preserved and change.files:
                # The orchestrator will not carry an untrusted Clean forward, so the
                # worktree must not either.
                wt.revert_last()
                self.steps[-1]["reverted"] = True
            return {
                "files_changed": change.files,
                "simplifications": [str(s) for s in claim.get("simplifications") or []],
                "behaviour_preserved": preserved,
                "notes": str(claim.get("notes") or ""),
                "_usage": tagged,
            }

        summary = change.stat or "(no files changed)"
        if change.patch:
            summary += "\n\n" + change.patch[:DIFF_IN_SUMMARY]
            if len(change.patch) > DIFF_IN_SUMMARY:
                summary += f"\n... ({len(change.patch) - DIFF_IN_SUMMARY} more characters of diff)"
        notes = f"built by {self.name}"
        if claim.get("diff_summary"):
            notes += f"; the builder's own summary (a claim, not evidence): {claim['diff_summary']}"
        if claim.get("self_notes"):
            notes += f"; builder notes: {claim['self_notes']}"
        if checked:
            notes += "\n" + checked
        return {"files_changed": change.files, "diff_summary": summary, "self_notes": notes,
                "_usage": tagged}

    @property
    def workdir(self) -> pathlib.Path | None:
        """Where the change lives while the line judges it."""
        return self.worktree.project_dir if self.worktree else None

    def measure(self) -> tuple[dict | None, str]:
        """The change so far, read from git, and its patch. (None, "") if none."""
        wt = self.worktree
        if wt is None or wt.tree == wt.base_tree:
            return None, ""
        from .approval import measure
        change = measure(wt.dir, wt.base_commit, wt.base_tree, wt.tree, wt.prefix)
        return change, wt.total().patch

    def finish(self, report: Any, *, write: bool = False,
               patch_path: pathlib.Path | None = None) -> list[str]:
        """Record the builder on the report, save the patch, and optionally apply it.

        Returns human-readable notes about what happened to the change.
        """
        notes: list[str] = []
        wt = self.worktree
        if report is not None:
            report.builder = self.describe()
        if wt is None:
            return notes
        try:
            total = wt.total()
            if not total.patch:
                notes.append(f"{self.name} produced no change")
                return notes
            if patch_path is not None:
                patch_path.parent.mkdir(parents=True, exist_ok=True)
                patch_path.write_text(total.patch, encoding="utf-8", newline="\n")
                notes.append(f"the change is saved as {patch_path}")
                if report is not None:
                    report.builder["patch"] = str(patch_path)
            if write:
                _git(wt.top, "apply", "--whitespace=nowarn", "-", input=total.patch)
                notes.append(f"applied to your working tree: {', '.join(total.files)}")
            else:
                notes.append("your working tree was not touched (pass --write to apply it)")
        finally:
            wt.remove()
            self.worktree = None
        return notes


class KeelSpecBuilder(ExternalBuilder):
    """The built-in Develop station, run in a throwaway worktree like an external one.

    Its own tools are already confined to one root; here that root is a worktree, so
    the change can be measured from git, checked, approved and put on a branch the
    same way as any other builder's -- and several can run at once.
    """

    name = "keelspec"
    vendor = "anthropic"

    def __init__(self, root: str | pathlib.Path = ".", *, fallback: Any,
                 coding_runner: Any = None, **kw):
        super().__init__(root, fallback=fallback, **kw)
        self._coding_runner = coding_runner
        self._station: Station | None = None
        self._schema: dict | None = None

    def executable(self) -> list[str]:
        return ["keelspec"]

    def probe_version(self) -> str:
        from . import __version__
        return __version__

    def run(self, station: Station, prompt: str, schema: dict | None = None) -> dict:
        self._station, self._schema = station, schema
        return super().run(station, prompt, schema)

    def invoke(self, prompt: str, cwd: pathlib.Path) -> tuple[str, dict]:
        if self._coding_runner is not None:
            runner = self._coding_runner(cwd)
        else:
            from .coding import CodingRunner
            runner = CodingRunner(root=cwd, write=True, fallback=self.fallback)
        if self.after_step is not None and hasattr(runner, "after_write"):
            runner.after_write = self.after_step
        data = runner.run(self._station, prompt, self._schema)
        usage = data.pop("_usage", None) or {}
        return json.dumps(data), usage


class ClaudeCodeBuilder(ExternalBuilder):
    """Claude Code in headless mode (``claude -p``).

    File edits are accepted inside the worktree; the shell and web tools are disabled
    by default. That is defence in depth only -- the diff check is the guarantee.
    """

    name = "claude-code"
    vendor = "anthropic"
    DISALLOWED = ("Bash", "WebFetch", "WebSearch")

    def __init__(self, root: str | pathlib.Path = ".", *, allow_shell: bool = False,
                 model: str | None = None, **kwargs: Any):
        super().__init__(root, **kwargs)
        self.allow_shell = allow_shell
        self.model = model

    def executable(self) -> list[str]:
        if self.command:
            return list(self.command)
        exe = os.getenv("KEELSPEC_CLAUDE_BIN") or shutil.which("claude")
        if not exe:
            raise BuilderError("claude-code: the `claude` CLI is not on PATH "
                               "(install Claude Code, or set KEELSPEC_CLAUDE_BIN)")
        return [exe]

    def invoke(self, prompt: str, cwd: pathlib.Path) -> tuple[str, dict]:
        args = [*self.executable(), "-p", "--output-format", "json",
                "--permission-mode", "acceptEdits"]
        if not self.allow_shell:
            args += ["--disallowedTools", *self.DISALLOWED]
        if self.model:
            args += ["--model", self.model]
        out = self._run_process(args, prompt, cwd)
        try:
            data = json.loads(out)
        except ValueError:
            return out, {}
        if data.get("is_error"):
            raise BuilderError(f"claude-code reported an error: {str(data.get('result'))[:600]}")
        # Keep what cost metrics need; the CLI's full usage block is per-iteration
        # detail that would bloat every run record.
        usage = {k: data[k] for k in ("total_cost_usd", "num_turns", "duration_ms") if k in data}
        tokens = data.get("usage") or {}
        usage.update({k: tokens[k] for k in ("input_tokens", "output_tokens",
                                             "cache_creation_input_tokens",
                                             "cache_read_input_tokens") if k in tokens})
        return str(data.get("result") or ""), usage


class CodexBuilder(ExternalBuilder):
    """OpenAI Codex CLI in non-interactive mode (``codex exec``), sandboxed to the
    worktree by Codex's own ``workspace-write`` mode."""

    name = "codex"
    vendor = "openai"

    def __init__(self, root: str | pathlib.Path = ".", *, model: str | None = None,
                 **kwargs: Any):
        super().__init__(root, **kwargs)
        self.model = model

    def executable(self) -> list[str]:
        if self.command:
            return list(self.command)
        exe = os.getenv("KEELSPEC_CODEX_BIN") or shutil.which("codex")
        if not exe:
            raise BuilderError("codex: the `codex` CLI is not on PATH "
                               "(install Codex CLI, or set KEELSPEC_CODEX_BIN)")
        return [exe]

    def invoke(self, prompt: str, cwd: pathlib.Path) -> tuple[str, dict]:
        with tempfile.TemporaryDirectory(prefix="keelspec-codex-") as tmp:
            last = pathlib.Path(tmp) / "last-message.txt"
            args = [*self.executable(), "exec", "--sandbox", "workspace-write",
                    "--cd", str(cwd), "--output-last-message", str(last)]
            if self.model:
                args += ["--model", self.model]
            out = self._run_process([*args, "-"], prompt, cwd)
            text = last.read_text(encoding="utf-8", errors="replace") if last.exists() else out
        return text, {}


# ── remote builders: the work happens on the vendor's side ───────────────────
REMOTE_INSTRUCTIONS = """\
You are the Develop station on a governed, agent-built lifecycle (KeelSpec).
Make the change on a new branch of this repository and open a pull request for it.

Do not edit: {protected}. Those are the product specification, its compiled bundle,
the gate's configuration and CI. A change that touches any of them is rejected.

Do not merge. A separate station tests your pull request, five critics try to refute
it, a deterministic gate judges it, and a person decides. What is judged is the
pull request's diff, not your description of it.
{continue_from}
The task:

"""

POLL_SECONDS = 30.0
REMOTE_TIMEOUT = 90 * 60         # a remote agent queues, clones and runs CI of its own


def _http_json(method: str, url: str, headers: dict, body: Any = None,
               timeout: float = 60.0) -> tuple[int, Any]:
    """One HTTP call with the standard library. Returns (status, parsed JSON or text)."""
    import urllib.error
    import urllib.request
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Accept": "application/json", "User-Agent": "keelspec",
        **({"Content-Type": "application/json"} if data is not None else {}), **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw, status = resp.read(), resp.status
    except urllib.error.HTTPError as exc:
        raw, status = exc.read(), exc.code
    except (urllib.error.URLError, OSError) as exc:
        raise BuilderError(f"{method} {url.split('?')[0]} failed: {exc}") from exc
    text = raw.decode("utf-8", errors="replace")
    try:
        return status, json.loads(text) if text else {}
    except ValueError:
        return status, text


def _github_repo(url: str) -> str | None:
    """``owner/repo`` from a GitHub remote or pull request URL, else None."""
    import re
    m = re.search(r"github\.com[:/]+([^/\s]+)/([^/\s]+?)(?:\.git)?(?:/|$)", url.strip())
    return f"{m.group(1)}/{m.group(2)}" if m else None


def _pr_number(url: str) -> int | None:
    import re
    m = re.search(r"/pull/(\d+)", url or "")
    return int(m.group(1)) if m else None


@dataclasses.dataclass
class RemoteState:
    """What a remote task says about itself on one poll."""
    done: bool                     # the agent has stopped working
    ok: bool = True                # it stopped without failing
    pr_url: str = ""               # the pull request it opened, if any
    pr_number: int | None = None
    branch: str = ""               # or the branch it pushed, if there is no PR
    detail: str = ""


class RemoteBuilder(ExternalBuilder):
    """Runs ST-04 through an agent that works on the vendor's side and answers with a
    pull request (Devin, Copilot coding agent).

    ``invoke`` opens the remote task, waits up to ``timeout`` for it to stop, fetches
    the pull request from ``origin`` and applies the pull request's own diff onto the
    worktree. From there the shared machinery takes over: Develop is computed from
    git, a protected path rolls the step back and fails, and nothing the agent says
    about its work is evidence. On timeout the task is cancelled where the vendor
    allows it, and Develop fails with no change.
    """

    remote_label = "remote task"

    def __init__(self, root: str | pathlib.Path = ".", *, http: Any = None,
                 sleep: Any = None, clock: Any = None,
                 poll_seconds: float | None = None, repo: str | None = None,
                 base_branch: str | None = None, **kwargs: Any):
        kwargs.setdefault("timeout", float(os.getenv("KEELSPEC_REMOTE_TIMEOUT", REMOTE_TIMEOUT)))
        super().__init__(root, **kwargs)
        import time
        self.http = http or _http_json
        self.sleep = sleep or time.sleep
        self.clock = clock or time.monotonic
        self.poll_seconds = poll_seconds if poll_seconds is not None else float(
            os.getenv("KEELSPEC_REMOTE_POLL_SECONDS", POLL_SECONDS))
        self._repo = repo
        self._base_branch = base_branch
        self.remote: dict = {}        # the last task and pull request, for the run record

    # ── what a subclass provides ─────────────────────────────────────────────
    def start(self, prompt: str) -> dict:
        """Open the remote task. Return a handle with at least ``id`` and ``url``."""
        raise NotImplementedError

    def poll(self, handle: dict) -> RemoteState:
        raise NotImplementedError

    def cancel(self, handle: dict) -> bool:
        """Stop the remote task if the vendor allows it. True if it was stopped."""
        return False

    # ── shared machinery ─────────────────────────────────────────────────────
    def executable(self) -> list[str]:
        return [self.name]

    def probe_version(self) -> str:
        return "remote"

    @property
    def repo(self) -> str:
        if self._repo is None:
            self._repo = os.getenv("KEELSPEC_GITHUB_REPO") or _github_repo(
                _git(self.root, "remote", "get-url", "origin", check=False)) or ""
        if not self._repo:
            raise BuilderError(f"{self.name}: cannot tell which GitHub repository to use; "
                               "set KEELSPEC_GITHUB_REPO=owner/repo or add an origin remote")
        return self._repo

    @property
    def base_branch(self) -> str:
        if self._base_branch is None:
            self._base_branch = os.getenv("KEELSPEC_BASE_BRANCH") or "main"
        return self._base_branch

    def _env(self, name: str) -> str:
        value = os.getenv(name, "").strip()
        if not value:
            raise BuilderError(f"{self.name}: set {name} in the environment")
        return value

    def invoke(self, prompt: str, cwd: pathlib.Path) -> tuple[str, dict]:
        previous = self.remote.get("pr_url", "")
        framed = REMOTE_INSTRUCTIONS.format(
            protected=", ".join(self.protected),
            continue_from=(f"\nThis is a repair. Push your fix to the pull request you "
                           f"opened before, {previous}, rather than opening a new one.\n"
                           if previous else "")) + self._task(prompt)
        handle = self.start(framed)
        self.remote = {"task": handle.get("id", ""), "task_url": handle.get("url", ""),
                       "pr_url": previous}
        started = self.clock()
        state = RemoteState(done=False)
        while True:
            state = self.poll(handle)
            if state.pr_url:
                self.remote["pr_url"] = state.pr_url
            if state.done:
                break
            if self.clock() - started >= self.timeout:
                stopped = self.cancel(handle)
                raise BuilderError(
                    f"{self.name}: no result within {int(self.timeout)}s; the "
                    f"{self.remote_label} {handle.get('url') or handle.get('id')} was "
                    f"{'stopped' if stopped else 'left running (it cannot be stopped from here)'}"
                    f", and Develop made no change")
            self.sleep(self.poll_seconds)
        if not state.ok:
            raise BuilderError(f"{self.name}: the {self.remote_label} "
                               f"{handle.get('url') or handle.get('id')} ended without a "
                               f"result ({state.detail or 'no detail'})")
        number = state.pr_number or _pr_number(state.pr_url) or _pr_number(previous)
        if number is None and not state.branch:
            raise BuilderError(f"{self.name}: the {self.remote_label} finished without "
                               f"opening a pull request ({state.detail or 'no detail'})")
        self._take(cwd, number, state.branch)
        self.remote["pr_url"] = self.remote.get("pr_url") or (
            f"https://github.com/{self.repo}/pull/{number}" if number else "")
        return state.detail, {}

    def run(self, station: Station, prompt: str, schema: dict | None = None) -> dict:
        if station.id == "ST-04b" or (station.id == "ST-04" and schema is CLEAN_SCHEMA):
            # Clean is an optional tidy-up; opening a second remote task (and paying
            # for it) to simplify a pull request is not worth it. Nothing changes.
            return {"files_changed": [], "simplifications": [], "behaviour_preserved": True,
                    "notes": f"Clean is skipped for the remote {self.name} builder"}
        out = super().run(station, prompt, schema)
        if station.id == "ST-04" and self.steps:
            self.steps[-1]["remote"] = dict(self.remote)
        return out

    @staticmethod
    def _task(prompt: str) -> str:
        # The local framing asks for a JSON reply and forbids commits; a remote agent
        # must commit and open a pull request, so only the task itself is passed on.
        marker = "The task:\n\n"
        return prompt.split(marker, 1)[1] if marker in prompt else prompt

    def _take(self, cwd: pathlib.Path, number: int | None, branch: str) -> None:
        """Make the worktree hold the base plus the pull request's own diff."""
        wt = self._ensure_worktree()
        ref = f"refs/pull/{number}/head" if number else f"refs/heads/{branch}"
        head = self._fetch(wt, ref)
        base = self._fetch(wt, f"refs/heads/{self.base_branch}", required=False)
        fork = _git(wt.dir, "merge-base", head, base, check=False).strip() if base else ""
        # Bytes end to end: a text pipe would rewrite line endings on Windows, and a
        # file's own CRLFs are content.
        patch = subprocess.run(["git", "diff", "--binary", fork or wt.base_commit, head],
                               cwd=wt.dir, capture_output=True, check=False).stdout
        _git(wt.dir, "read-tree", "--reset", "-u", wt.base_tree)
        _git(wt.dir, "clean", "-fdq")
        if not patch.strip():
            return
        # Applied to the index, not the files: blobs there are stored as committed, so
        # line-ending conversion in the checkout cannot make a good patch fail.
        proc = subprocess.run(["git", "apply", "--cached", "--whitespace=nowarn", "-"],
                              cwd=wt.dir, input=patch, capture_output=True)
        if proc.returncode != 0:
            _git(wt.dir, "read-tree", "--reset", "-u", wt.tree)
            _git(wt.dir, "clean", "-fdq")
            why = proc.stderr.decode("utf-8", errors="replace").strip()[:300]
            raise BuilderError(f"{self.name}: the pull request does not apply to this "
                               f"checkout ({why}); update your branch from "
                               f"{self.base_branch} and run again")
        applied = _git(wt.dir, "write-tree").strip()
        _git(wt.dir, "read-tree", "--reset", wt.base_tree)        # index back to the base
        _git(wt.dir, "read-tree", "--reset", "-u", applied)       # then move files to it

    def _fetch(self, wt: Worktree, ref: str, *, required: bool = True) -> str:
        proc = subprocess.run(["git", "fetch", "--no-tags", "--quiet", "origin", ref],
                              cwd=wt.dir, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            if not required:
                return ""
            raise BuilderError(f"{self.name}: cannot fetch {ref} from origin: "
                               f"{proc.stderr.strip()[:300]}")
        return _git(wt.dir, "rev-parse", "FETCH_HEAD").strip()

    def describe(self) -> dict:
        return {**super().describe(), "remote": dict(self.remote)}


class DevinBuilder(RemoteBuilder):
    """Devin, through the v3 sessions API. Needs ``DEVIN_API_KEY`` (a service user or
    personal token with permission to use sessions) and ``DEVIN_ORG_ID``."""

    name = "devin"
    vendor = "cognition"
    remote_label = "Devin session"
    API = "https://api.devin.ai/v3/organizations"
    # status values after which the session is not working any more
    STOPPED = frozenset({"exit", "error", "suspended"})

    def _url(self, *parts: str) -> str:
        return "/".join([os.getenv("KEELSPEC_DEVIN_API") or self.API,
                         self._env("DEVIN_ORG_ID"), "sessions", *parts])

    def _auth(self) -> dict:
        return {"Authorization": f"Bearer {self._env('DEVIN_API_KEY')}"}

    def _call(self, method: str, url: str, body: Any = None) -> dict:
        status, data = self.http(method, url, self._auth(), body)
        if status >= 400 or not isinstance(data, dict):
            detail = data.get("detail") or data.get("title") if isinstance(data, dict) else data
            raise BuilderError(f"devin: {method} {url.rsplit('/', 2)[-2:]} returned HTTP "
                               f"{status}: {str(detail)[:300]}")
        return data

    def start(self, prompt: str) -> dict:
        data = self._call("POST", self._url(), {
            "prompt": prompt, "repos": [self.repo], "title": "KeelSpec ST-04 Develop",
            "tags": ["keelspec"]})
        sid = str(data.get("session_id") or "")
        if not sid:
            raise BuilderError("devin: the new session has no session_id")
        return {"id": sid if sid.startswith("devin-") else f"devin-{sid}",
                "url": str(data.get("url") or "")}

    def poll(self, handle: dict) -> RemoteState:
        data = self._call("GET", self._url(handle["id"]))
        status, detail = str(data.get("status") or ""), str(data.get("status_detail") or "")
        prs = [p for p in data.get("pull_requests") or [] if isinstance(p, dict) and p.get("pr_url")]
        pr_url = str(prs[-1]["pr_url"]) if prs else ""
        if status == "running" and detail == "finished":
            return RemoteState(True, True, pr_url, detail="finished")
        if status in self.STOPPED:
            # A session that stopped with a pull request has delivered; one that
            # stopped without one, or on an error, has not.
            ok = status != "error" and bool(pr_url)
            return RemoteState(True, ok, pr_url, detail=f"{status}: {detail or 'no detail'}")
        if detail in ("waiting_for_user", "waiting_for_approval"):
            return RemoteState(True, bool(pr_url), pr_url,
                               detail=f"Devin is {detail.replace('_', ' ')}")
        return RemoteState(False, True, pr_url, detail=f"{status}: {detail}")

    def cancel(self, handle: dict) -> bool:
        try:
            self._call("DELETE", self._url(handle["id"]))
            return True
        except BuilderError:
            return False


class CopilotBuilder(RemoteBuilder):
    """GitHub Copilot coding agent, through the Agent Tasks API. Needs ``GITHUB_TOKEN``
    (or ``GH_TOKEN``): a user token with the Agent tasks permission on the repository,
    and a Copilot plan that includes the coding agent."""

    name = "copilot"
    vendor = "github"
    remote_label = "Copilot task"
    API = "https://api.github.com"
    FAILED = frozenset({"failed", "timed_out", "cancelled"})
    STOPPED = frozenset({"completed", "idle", "waiting_for_user"})

    def __init__(self, root: str | pathlib.Path = ".", **kwargs: Any):
        super().__init__(root, **kwargs)
        self._pr_cache: dict[int, int] = {}

    def _auth(self) -> dict:
        token = os.getenv("GITHUB_TOKEN", "").strip() or os.getenv("GH_TOKEN", "").strip()
        if not token:
            raise BuilderError("copilot: set GITHUB_TOKEN (or GH_TOKEN) in the environment")
        return {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2026-03-10"}

    def _url(self, *parts: str) -> str:
        return "/".join([os.getenv("KEELSPEC_GITHUB_API") or self.API,
                         "agents", "repos", self.repo, "tasks", *parts])

    def _call(self, method: str, url: str, body: Any = None) -> dict:
        status, data = self.http(method, url, self._auth(), body)
        if status >= 400 or not isinstance(data, dict):
            detail = data.get("message") if isinstance(data, dict) else data
            raise BuilderError(f"copilot: {method} agent task returned HTTP {status}: "
                               f"{str(detail)[:300]}")
        return data

    def start(self, prompt: str) -> dict:
        body: dict = {"prompt": prompt, "base_ref": self.base_branch,
                      "create_pull_request": True}
        if self.remote.get("branch"):
            body["head_ref"] = self.remote["branch"]     # a repair continues the branch
        data = self._call("POST", self._url(), body)
        tid = str(data.get("id") or "")
        if not tid:
            raise BuilderError("copilot: the new task has no id")
        return {"id": tid, "url": str(data.get("html_url") or "")
                or f"https://github.com/{self.repo} (agent task {tid})"}

    def _pr_from_artifact(self, pull_id: Any) -> int | None:
        """The pull request number for a task's ``pull`` artifact. Its ``data.id`` is
        documented only as an int64, so it is matched against the repository's pull
        requests by database id first, then by number."""
        try:
            wanted = int(pull_id)
        except (TypeError, ValueError):
            return None
        if wanted in self._pr_cache:
            return self._pr_cache[wanted]
        status, pulls = self.http(
            "GET", f"{os.getenv('KEELSPEC_GITHUB_API') or self.API}/repos/{self.repo}/pulls"
                   f"?state=all&sort=created&direction=desc&per_page=50", self._auth(), None)
        found = None
        if status < 400 and isinstance(pulls, list):
            found = next((p.get("number") for p in pulls if p.get("id") == wanted), None) \
                or next((p.get("number") for p in pulls if p.get("number") == wanted), None)
        if found:
            self._pr_cache[wanted] = int(found)
        return int(found) if found else None

    def poll(self, handle: dict) -> RemoteState:
        data = self._call("GET", self._url(handle["id"]))
        state = str(data.get("state") or "")
        number, branch = None, ""
        for art in data.get("artifacts") or []:
            if not isinstance(art, dict):
                continue
            info = art.get("data") or {}
            if art.get("type") == "pull" and info.get("id") is not None:
                number = self._pr_from_artifact(info["id"]) or number
            elif info.get("head_ref"):
                branch = str(info["head_ref"])
        if branch:
            self.remote["branch"] = branch
        pr_url = f"https://github.com/{self.repo}/pull/{number}" if number else ""
        if state in self.FAILED:
            return RemoteState(True, False, pr_url, number, branch, f"task {state}")
        if state in self.STOPPED:
            return RemoteState(True, bool(number or branch), pr_url, number, branch,
                               f"task {state}")
        return RemoteState(False, True, pr_url, number, branch, f"task {state}")


BUILDERS = {"keelspec": KeelSpecBuilder, "claude-code": ClaudeCodeBuilder,
            "codex": CodexBuilder, "devin": DevinBuilder, "copilot": CopilotBuilder}
