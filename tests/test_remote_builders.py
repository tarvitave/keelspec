"""FEAT-async-builder-adapters: Devin and Copilot coding agent at ST-04.

The vendor APIs are a scripted stand-in, and "GitHub" is a local bare repository that
holds each pull request at ``refs/pull/<n>/head``, the way GitHub serves them. So the
tests run offline, and what is judged is always a diff fetched with git.
"""
from __future__ import annotations

import pathlib
import re
import subprocess

import pytest

from keelspec.builders import (
    BuilderError,
    CopilotBuilder,
    DevinBuilder,
    ProtectedPathTouched,
    _github_repo,
    protected_paths,
)
from keelspec.cli import _build_parser
from keelspec.config import ArtifactType, Config
from keelspec.orchestration import BY_ID, CLEAN_SCHEMA, StubRunner


def _git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                           "-c", "init.defaultBranch=main", *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout


class GitHub:
    """A bare 'origin' and a scratch clone to make pull requests from."""

    def __init__(self, tmp: pathlib.Path):
        self.bare = tmp / "origin.git"
        _git(tmp, "init", "-q", "--bare", str(self.bare))
        self.scratch = tmp / "scratch"
        _git(tmp, "clone", "-q", str(self.bare), str(self.scratch))
        (self.scratch / "product" / "features").mkdir(parents=True)
        (self.scratch / "src").mkdir()
        (self.scratch / "product" / "features" / "FEAT-x.md").write_text("---\nid: FEAT-x\n---\n")
        (self.scratch / "src" / "app.py").write_text("def total(xs):\n    return sum(xs)\n")
        _git(self.scratch, "add", "-A")
        _git(self.scratch, "commit", "-qm", "base")
        _git(self.scratch, "push", "-q", "origin", "HEAD:main")
        self.base = _git(self.scratch, "rev-parse", "HEAD").strip()

    def pull_request(self, number: int, files: dict[str, str], on: str | None = None) -> None:
        _git(self.scratch, "checkout", "-q", "--detach", on or self.base)
        for path, content in files.items():
            target = self.scratch / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
        _git(self.scratch, "add", "-A")
        _git(self.scratch, "commit", "-qm", f"pr {number}")
        _git(self.scratch, "push", "-q", "-f", "origin", f"HEAD:refs/pull/{number}/head")

    def advance_main(self, files: dict[str, str]) -> None:
        _git(self.scratch, "checkout", "-q", "--detach", "origin/main")
        _git(self.scratch, "pull", "-q", "origin", "main")
        for path, content in files.items():
            (self.scratch / path).write_text(content)
        _git(self.scratch, "commit", "-qam", "upstream")
        _git(self.scratch, "push", "-q", "origin", "HEAD:main")


@pytest.fixture()
def gh(tmp_path):
    return GitHub(tmp_path)


@pytest.fixture()
def repo(tmp_path, gh):
    root = tmp_path / "repo"
    _git(tmp_path, "clone", "-q", str(gh.bare), str(root))
    return root


class Api:
    """Scripted HTTP: a list of (status, body) per (method, url-fragment)."""

    def __init__(self, routes: dict[tuple[str, str], list]):
        self.routes = {k: list(v) for k, v in routes.items()}
        self.calls: list[tuple[str, str, dict | None]] = []

    def __call__(self, method, url, headers, body=None):
        self.calls.append((method, url, body))
        for (m, frag), replies in self.routes.items():
            if m == method and frag in url and replies:
                return replies.pop(0) if len(replies) > 1 else replies[0]
        return 404, {"message": "not scripted"}


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def _protected():
    cfg = Config(types=[ArtifactType(name="features", dir="features")])
    return protected_paths(cfg, config_path="product.config.yaml")


def _devin(repo, api, clock=None, **kw):
    clock = clock or Clock()
    return DevinBuilder(repo, fallback=StubRunner(), protected=_protected(), http=api,
                        sleep=clock.sleep, clock=clock, poll_seconds=30,
                        repo="acme/shop", **kw)


@pytest.fixture(autouse=True)
def creds(monkeypatch):
    monkeypatch.setenv("DEVIN_API_KEY", "cog_test")
    monkeypatch.setenv("DEVIN_ORG_ID", "org-test")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_test")


def _session(status, detail, pr=None):
    return 200, {"session_id": "devin-abc", "url": "https://app.devin.ai/sessions/abc",
                 "status": status, "status_detail": detail,
                 "pull_requests": [{"pr_url": pr, "pr_state": "open"}] if pr else []}


PR7 = "https://github.com/acme/shop/pull/7"


# ── Devin ────────────────────────────────────────────────────────────────────
def test_devin_waits_for_the_pull_request_and_measures_its_diff(repo, gh):
    gh.pull_request(7, {"src/app.py": "def total(xs):\n    return sum(xs) or 0\n",
                        "src/new.py": "X = 1\n"})
    api = Api({("POST", "/sessions"): [(200, {"session_id": "abc", "url": "https://app.devin.ai/sessions/abc"})],
               ("GET", "/sessions/devin-abc"): [_session("running", "working"),
                                                _session("running", "working", PR7),
                                                _session("running", "finished", PR7)]})
    b = _devin(repo, api)
    out = b.run(BY_ID["ST-04"], "implement it")
    assert out["files_changed"] == ["src/app.py", "src/new.py"]
    assert "return sum(xs) or 0" in out["diff_summary"]
    record = b.describe()
    assert record["name"] == "devin" and record["vendor"] == "cognition"
    assert record["remote"]["task"] == "devin-abc" and record["remote"]["pr_url"] == PR7
    assert record["steps"][-1]["remote"]["pr_url"] == PR7
    # The session was given the repository and told it cannot touch the spec.
    _, url, body = api.calls[0]
    assert url == "https://api.devin.ai/v3/organizations/org-test/sessions"
    assert body["repos"] == ["acme/shop"] and "product/" in body["prompt"]
    assert "implement it" in body["prompt"]
    # The user's tree is untouched until the change is applied.
    assert "or 0" not in (repo / "src" / "app.py").read_text()
    b.finish(None)


def test_only_the_pull_requests_own_diff_counts_when_main_has_moved(repo, gh):
    gh.pull_request(7, {"src/new.py": "X = 1\n"})
    gh.advance_main({"src/app.py": "def total(xs):\n    return 0\n"})   # someone else's work
    api = Api({("POST", "/sessions"): [(200, {"session_id": "devin-abc", "url": "u"})],
               ("GET", "/sessions/devin-abc"): [_session("running", "finished", PR7)]})
    b = _devin(repo, api)
    out = b.run(BY_ID["ST-04"], "implement it")
    assert out["files_changed"] == ["src/new.py"]
    b.finish(None)


def test_a_pull_request_that_edits_the_spec_fails_develop(repo, gh):
    gh.pull_request(7, {"product/features/FEAT-x.md": "---\nid: FEAT-x\nstatus: shipped\n---\n",
                        "src/app.py": "pass\n"})
    api = Api({("POST", "/sessions"): [(200, {"session_id": "devin-abc", "url": "u"})],
               ("GET", "/sessions/devin-abc"): [_session("running", "finished", PR7)]})
    b = _devin(repo, api)
    with pytest.raises(ProtectedPathTouched, match=re.escape("product/features/FEAT-x.md")):
        b.run(BY_ID["ST-04"], "implement it")
    wt = b.worktree.project_dir
    assert "status" not in (wt / "product" / "features" / "FEAT-x.md").read_text()
    assert (wt / "src" / "app.py").read_text().startswith("def total")
    b.finish(None)


def test_on_timeout_devin_is_stopped_and_develop_makes_no_change(repo, gh):
    api = Api({("POST", "/sessions"): [(200, {"session_id": "devin-abc", "url": "https://app.devin.ai/sessions/abc"})],
               ("GET", "/sessions/devin-abc"): [_session("running", "working")],
               ("DELETE", "/sessions/devin-abc"): [_session("exit", "user_request")]})
    clock = Clock()
    b = _devin(repo, api, clock, timeout=120)
    with pytest.raises(BuilderError, match=r"no result within 120s.*was stopped.*no change"):
        b.run(BY_ID["ST-04"], "implement it")
    assert ("DELETE", "https://api.devin.ai/v3/organizations/org-test/sessions/devin-abc", None) \
        in api.calls
    assert b.worktree.tree == b.worktree.base_tree
    assert b.describe()["remote"]["task"] == "devin-abc"
    b.finish(None)


@pytest.mark.parametrize("reply, words", [
    (_session("error", "error"), "ended without a result"),
    (_session("suspended", "out_of_credits"), "out_of_credits"),
    (_session("running", "finished"), "without opening a pull request"),
])
def test_a_session_that_delivers_nothing_fails_develop(repo, reply, words):
    api = Api({("POST", "/sessions"): [(200, {"session_id": "devin-abc", "url": "u"})],
               ("GET", "/sessions/devin-abc"): [reply]})
    b = _devin(repo, api)
    with pytest.raises(BuilderError, match=words):
        b.run(BY_ID["ST-04"], "implement it")
    b.finish(None)


def test_a_repair_asks_devin_to_push_to_the_same_pull_request(repo, gh):
    gh.pull_request(7, {"src/new.py": "X = 1\n"})
    api = Api({("POST", "/sessions"): [(200, {"session_id": "devin-abc", "url": "u"})],
               ("GET", "/sessions/devin-abc"): [_session("running", "finished", PR7)]})
    b = _devin(repo, api)
    b.run(BY_ID["ST-04"], "implement it")
    gh.pull_request(7, {"src/new.py": "X = 2\n"})          # the fix lands on the same PR
    out = b.run(BY_ID["ST-04"], "the tests failed: X must be 2")
    assert "This is a repair" in api.calls[-2][2]["prompt"] and PR7 in api.calls[-2][2]["prompt"]
    assert out["files_changed"] == ["src/new.py"] and "X = 2" in out["diff_summary"]
    b.finish(None)


def test_clean_is_skipped_without_a_remote_task(repo):
    api = Api({})
    b = _devin(repo, api)
    out = b.run(BY_ID["ST-04b"], "tidy it", CLEAN_SCHEMA)
    assert out["files_changed"] == [] and out["behaviour_preserved"] is True
    assert api.calls == []


def test_missing_credentials_are_named(repo, monkeypatch):
    monkeypatch.delenv("DEVIN_ORG_ID")
    b = _devin(repo, Api({}))
    with pytest.raises(BuilderError, match="set DEVIN_ORG_ID"):
        b.run(BY_ID["ST-04"], "implement it")
    b.finish(None)


# ── Copilot ──────────────────────────────────────────────────────────────────
def _copilot(repo, api, clock=None):
    clock = clock or Clock()
    return CopilotBuilder(repo, fallback=StubRunner(), protected=_protected(), http=api,
                          sleep=clock.sleep, clock=clock, poll_seconds=30, repo="acme/shop")


def _task(state, artifacts=()):
    return 200, {"id": "task-1", "state": state, "artifacts": list(artifacts),
                 "html_url": "https://github.com/acme/shop/tasks/task-1"}


def test_copilot_resolves_its_pull_request_and_measures_the_diff(repo, gh):
    gh.pull_request(12, {"src/app.py": "def total(xs):\n    return sum(xs, 0)\n"})
    api = Api({("POST", "/agents/repos/acme/shop/tasks"): [(201, {"id": "task-1", "html_url": "https://github.com/acme/shop/tasks/task-1"})],
               ("GET", "/tasks/task-1"): [_task("in_progress"),
                                          _task("completed", [{"provider": "github", "type": "pull",
                                                               "data": {"id": 987654321, "global_id": "PR_x"}}])],
               ("GET", "/repos/acme/shop/pulls"): [(200, [{"id": 111, "number": 11},
                                                          {"id": 987654321, "number": 12}])]})
    b = _copilot(repo, api)
    out = b.run(BY_ID["ST-04"], "implement it")
    assert out["files_changed"] == ["src/app.py"]
    assert b.describe()["remote"]["pr_url"] == "https://github.com/acme/shop/pull/12"
    assert b.describe()["vendor"] == "github"
    _, url, body = api.calls[0]
    assert url == "https://api.github.com/agents/repos/acme/shop/tasks"
    assert body["base_ref"] == "main" and body["create_pull_request"] is True
    b.finish(None)


def test_copilot_falls_back_to_the_branch_it_pushed(repo, gh):
    _git(gh.scratch, "checkout", "-q", "--detach", gh.base)
    (gh.scratch / "src" / "new.py").write_text("Y = 1\n")
    _git(gh.scratch, "add", "-A")
    _git(gh.scratch, "commit", "-qm", "branch")
    _git(gh.scratch, "push", "-q", "origin", "HEAD:refs/heads/copilot/fix-1")
    api = Api({("POST", "/tasks"): [(201, {"id": "task-1"})],
               ("GET", "/tasks/task-1"): [_task("completed", [{"provider": "github", "type": "branch",
                                                               "data": {"head_ref": "copilot/fix-1",
                                                                        "base_ref": "main"}}])]})
    b = _copilot(repo, api)
    assert b.run(BY_ID["ST-04"], "implement it")["files_changed"] == ["src/new.py"]
    b.finish(None)


@pytest.mark.parametrize("state", ["failed", "timed_out", "cancelled"])
def test_a_copilot_task_that_fails_fails_develop(repo, state):
    api = Api({("POST", "/tasks"): [(201, {"id": "task-1"})],
               ("GET", "/tasks/task-1"): [_task(state)]})
    b = _copilot(repo, api)
    with pytest.raises(BuilderError, match=f"task {state}"):
        b.run(BY_ID["ST-04"], "implement it")
    b.finish(None)


def test_a_copilot_timeout_says_the_task_was_left_running(repo):
    api = Api({("POST", "/tasks"): [(201, {"id": "task-1"})],
               ("GET", "/tasks/task-1"): [_task("in_progress")]})
    b = CopilotBuilder(repo, fallback=StubRunner(), protected=_protected(), http=api,
                       sleep=Clock().sleep, clock=Clock(), poll_seconds=30, repo="acme/shop",
                       timeout=0)
    with pytest.raises(BuilderError, match="left running"):
        b.run(BY_ID["ST-04"], "implement it")
    b.finish(None)


# ── wiring ───────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("url, expected", [
    ("git@github.com:acme/shop.git", "acme/shop"),
    ("https://github.com/acme/shop.git", "acme/shop"),
    ("https://github.com/acme/shop", "acme/shop"),
    ("https://github.com/acme/shop/pull/7", "acme/shop"),
    ("https://gitlab.com/acme/shop.git", None),
])
def test_the_repository_comes_from_the_origin_url(url, expected):
    assert _github_repo(url) == expected


@pytest.mark.parametrize("command", ["orchestrate", "line"])
def test_the_cli_offers_the_remote_builders(command):
    for name in ("devin", "copilot"):
        args = _build_parser().parse_args([command, "FEAT-x", "--builder", name])
        assert args.builder == name
