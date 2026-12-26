"""FEAT-github-check-evidence: a GitHub check run as required evidence, accepted only
from the GitHub App the team names.

Every test reads check runs from a local fake of GitHub's check-runs endpoint. Nothing
here reaches GitHub.
"""
# ruff: noqa: F811  (the shared fixtures from test_factory are parameters here)
from __future__ import annotations

import http.server
import json
import threading
import urllib.parse

import pytest
from test_factory import CLEAN_OK, _git, _orchestrate, agent, line_env, repo  # noqa: F401
from test_gate_evidence import EDIT, _require

from keelspec import gate_evidence as G
from keelspec.config import Delivery, EvidenceSource, RiskTier

SHA = "a" * 40
TOKEN = "ghs_FAKE-TOKEN-NEVER-PRINTED"
SCANNER = {"id": 57789, "slug": "codeql-ish"}
ACTIONS = {"id": G.ACTIONS_APP_ID, "slug": "github-actions"}


def _run(i, app=SCANNER, conclusion="success", status="completed", name="scan",
         completed_at="2026-12-24T09:00:00Z") -> dict:
    return {"id": i, "name": name, "status": status,
            "conclusion": conclusion if status == "completed" else None,
            "completed_at": completed_at if status == "completed" else None,
            "app": dict(app), "output": {"title": "SECRET-OUTPUT-TITLE",
                                         "summary": "SECRET-OUTPUT-SUMMARY"}}


class FakeGitHub:
    """``answers`` is a list of states, one per poll: each a list of runs, or an int
    HTTP status to fail with. The last state repeats."""

    def __init__(self):
        self.answers: list = [[]]
        self.requests: list[dict] = []
        self.polls = 0
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                url = urllib.parse.urlparse(self.path)
                q = dict(urllib.parse.parse_qsl(url.query))
                fake.requests.append({"path": url.path, "query": q,
                                      "auth": self.headers.get("Authorization")})
                page = int(q.get("page", "1"))
                if page == 1:
                    fake.polls += 1
                state = fake.answers[min(fake.polls, len(fake.answers)) - 1]
                if isinstance(state, int):
                    self.send_response(state)
                    if state == 403:
                        self.send_header("X-RateLimit-Remaining", "0")
                    self.end_headers()
                    return
                runs = [r for r in state if r["name"] == q.get("check_name")]
                per = int(q.get("per_page", "30"))
                body = {"total_count": len(runs),
                        "check_runs": runs[(page - 1) * per: page * per]}
                data = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"


@pytest.fixture
def gh(monkeypatch, tmp_path):
    fake = FakeGitHub()
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"head": {"sha": SHA}}}))
    monkeypatch.setenv("GITHUB_API_URL", fake.url)
    monkeypatch.setenv("GITHUB_REPOSITORY", "shelter/pet-store")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    monkeypatch.setattr(G, "POLL_SECONDS", 0.01)
    yield fake
    fake.server.shutdown()


def _src(**kw) -> EvidenceSource:
    return EvidenceSource(**{"id": "codeql", "kind": "github_check", "name": "scan",
                             "app_id": SCANNER["id"], "timeout": 0, **kw})


def _judge(src, tmp_path):
    [res] = G.evaluate([src], tmp_path, mode="ci")
    return res


# ── configuration (PAC-091, PAC-092) ─────────────────────────────────────────
def test_config_needs_a_name_an_app_id_and_known_conclusions():
    d = Delivery(evidence=[
        EvidenceSource(id="a", kind="github_check"),
        EvidenceSource(id="b", kind="github_check", name="scan", app_id="codeql"),
        EvidenceSource(id="c", kind="github_check", name="scan", app_id=1,
                       accept=["success", "failure"]),
        EvidenceSource(id="d", kind="github_check", name="scan", app_id=1, accept=[]),
        EvidenceSource(id="ok", kind="github_check", name="scan", app_id=1,
                       accept=["success", "neutral", "skipped"])],
        tiers=[RiskTier(name="high", require_evidence=["ok"])])
    found = G.config_problems(d)
    assert {c for c, _, _ in found} == {"PAC-091"}
    fields = sorted(f for _, _, f in found)
    assert fields == ["delivery.evidence[0].app_id", "delivery.evidence[0].name",
                      "delivery.evidence[1].app_id", "delivery.evidence[2].accept",
                      "delivery.evidence[3].accept"]


@pytest.mark.parametrize("reason", [None, "", "   "])
def test_the_actions_app_needs_a_written_reason(reason):
    d = Delivery(evidence=[EvidenceSource(id="ci", kind="github_check", name="test",
                                          app_id=G.ACTIONS_APP_ID, trust_actions_app=reason)])
    [(code, message, field)] = G.config_problems(d)
    assert code == "PAC-092" and field.endswith("trust_actions_app")
    assert "workflow files" in message and "NFR-evidence-not-supplied-by-the-change" in message


def test_the_opt_in_clears_pac_092():
    d = Delivery(evidence=[EvidenceSource(
        id="ci", kind="github_check", name="test", app_id=G.ACTIONS_APP_ID,
        trust_actions_app="org ruleset 'required-ci' runs these workflows from main")])
    assert G.config_problems(d) == []


# ── reading check runs ───────────────────────────────────────────────────────
def test_a_pass_from_the_named_app_on_the_pr_head(gh, tmp_path):
    gh.answers = [[_run(7)]]
    res = _judge(_src(), tmp_path)
    assert res.result == "pass", res.reason
    assert res.bound == {"commit": SHA}
    assert res.check == {"id": 7, "app_id": SCANNER["id"], "app_slug": "codeql-ish",
                         "conclusion": "success"}
    [req] = gh.requests
    assert req["path"] == f"/repos/shelter/pet-store/commits/{SHA}/check-runs"
    assert req["query"]["check_name"] == "scan" and req["query"]["filter"] == "all"
    assert req["auth"] == f"Bearer {TOKEN}"
    text = json.dumps(res.to_dict())
    assert "SECRET-OUTPUT" not in text and TOKEN not in text


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "timed_out",
                                        "action_required", "stale", "neutral", "skipped"])
def test_every_other_conclusion_fails_unless_listed(gh, tmp_path, conclusion):
    gh.answers = [[_run(7, conclusion=conclusion)]]
    res = _judge(_src(), tmp_path)
    assert res.result == "fail" and f"conclusion {conclusion} is not in accept" in res.reason


@pytest.mark.parametrize("conclusion", ["neutral", "skipped"])
def test_neutral_and_skipped_count_only_when_listed(gh, tmp_path, conclusion):
    gh.answers = [[_run(7, conclusion=conclusion)]]
    assert _judge(_src(accept=["success", conclusion]), tmp_path).result == "pass"


def test_a_same_name_run_from_another_app_is_ignored_and_said(gh, tmp_path):
    impostor = {"id": 999, "slug": "someones-app"}
    gh.answers = [[_run(8, app=impostor)]]
    res = _judge(_src(), tmp_path)
    assert res.result == "fail" and "no check run named 'scan' from app 57789" in res.reason
    assert "1 check run(s) named 'scan' from other apps were seen and ignored" in res.reason

    gh.answers = [[_run(8, app=impostor), _run(9, conclusion="failure")]]
    gh.polls = 0
    res = _judge(_src(), tmp_path)
    assert res.result == "fail" and res.check["id"] == 9
    assert "1 same-name check run(s) from other apps ignored" in res.reason


def test_after_a_re_run_the_latest_completed_run_decides(gh, tmp_path):
    gh.answers = [[_run(5, conclusion="failure", completed_at="2026-12-24T09:00:00Z"),
                   _run(6, conclusion="success", completed_at="2026-12-24T09:30:00Z")]]
    assert _judge(_src(), tmp_path).result == "pass"
    gh.answers = [[_run(5, conclusion="success", completed_at="2026-12-24T09:00:00Z"),
                   _run(6, conclusion="failure", completed_at="2026-12-24T09:30:00Z")]]
    gh.polls = 0
    assert _judge(_src(), tmp_path).result == "fail"


def test_pagination_past_100_runs(gh, tmp_path):
    other = {"id": 4, "slug": "noise"}
    gh.answers = [[_run(i, app=other) for i in range(1, 151)] +
                  [_run(500, completed_at="2026-12-24T10:00:00Z")]]
    res = _judge(_src(), tmp_path)
    assert res.result == "pass" and res.check["id"] == 500
    assert [r["query"]["page"] for r in gh.requests] == ["1", "2"]
    assert "150 same-name" in res.reason


def test_a_run_in_progress_is_waited_for(gh, tmp_path):
    gh.answers = [[_run(7, status="queued")], [_run(7, status="in_progress")], [_run(7)]]
    res = _judge(_src(timeout=30), tmp_path)
    assert res.result == "pass" and gh.polls == 3


def test_a_run_that_never_completes_times_out(gh, tmp_path):
    gh.answers = [[_run(7, status="in_progress")]]
    res = _judge(_src(timeout=0), tmp_path)
    assert res.result == "fail" and "did not complete within 0s" in res.reason


def test_a_run_that_appears_late_is_waited_for(gh, tmp_path):
    gh.answers = [[], [_run(7)]]
    assert _judge(_src(timeout=30), tmp_path).result == "pass"


@pytest.mark.parametrize("status,words", [(401, "refused the request (HTTP 401)"),
                                          (404, "refused the request (HTTP 404)"),
                                          (403, "rate limited"), (429, "rate limited")])
def test_each_api_failure_fails_and_says_which(gh, tmp_path, status, words):
    gh.answers = [status]
    res = _judge(_src(), tmp_path)
    assert res.result == "fail" and words in res.reason and TOKEN not in res.reason


def test_a_missing_token_a_missing_repository_and_a_network_error(gh, tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN")
    res = _judge(_src(), tmp_path)
    assert res.result == "fail" and "no token: GITHUB_TOKEN is not set" in res.reason
    monkeypatch.setenv("SCAN_TOKEN", TOKEN)
    gh.answers = [[_run(7)]]
    assert _judge(_src(token_env="SCAN_TOKEN"), tmp_path).result == "pass"

    monkeypatch.delenv("GITHUB_REPOSITORY")
    assert "no repository" in _judge(_src(token_env="SCAN_TOKEN"), tmp_path).reason

    monkeypatch.setenv("GITHUB_REPOSITORY", "shelter/pet-store")
    monkeypatch.setenv("GITHUB_API_URL", "http://127.0.0.1:9")        # nothing listens
    res = _judge(_src(token_env="SCAN_TOKEN"), tmp_path)
    assert res.result == "fail" and "network error" in res.reason


def test_without_an_event_payload_head_is_read(gh, tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_EVENT_PATH")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "x")
    head = _git(tmp_path, "rev-parse", "HEAD").strip()
    gh.answers = [[_run(7)]]
    res = _judge(_src(), tmp_path)
    assert res.bound == {"commit": head} and head in gh.requests[0]["path"]


def test_the_actions_opt_in_travels_with_the_result(gh, tmp_path):
    why = "org ruleset 'required-ci' runs these workflows from main"
    gh.answers = [[_run(7, app=ACTIONS, name="test")]]
    res = _judge(_src(name="test", app_id=G.ACTIONS_APP_ID, trust_actions_app=why), tmp_path)
    assert res.result == "pass" and res.to_dict()["trust"] == {"actions_app": why}
    assert _judge(_src(), tmp_path).trust == {}


def test_in_the_line_a_check_run_is_pending(tmp_path):
    [res] = G.evaluate([_src(app_id=G.ACTIONS_APP_ID, trust_actions_app="ruleset")],
                       tmp_path, mode="line")
    assert res.result == "pending" and res.trust == {"actions_app": "ruleset"}


# ── the line and merge-check, end to end ─────────────────────────────────────
def test_the_line_leaves_it_pending_and_merge_check_reads_the_check_run(
        repo, agent, line_env, capsys, gh):
    from keelspec.cli import main
    why = "org ruleset 'required-ci' runs these workflows from main"
    _require(repo, "    - id: ci-tests\n      kind: github_check\n      name: test\n"
                   f"      app_id: {G.ACTIONS_APP_ID}\n      timeout: 0\n"
                   f"      trust_actions_app: \"{why}\"\n", "ci-tests")
    line_env(agent(EDIT, CLEAN_OK))
    code, report, _ = _orchestrate(repo, capsys, "--branch")
    assert code == 0 and report["approval"]["route"] == "ai", report["approval"]
    [ev] = report["evidence"]
    assert ev["result"] == "pending" and ev["trust"] == {"actions_app": why}

    ci = repo.parent / "ci"
    _git(repo.parent, "clone", "-q", "--branch", "keelspec/FEAT-x", str(repo), str(ci))
    capsys.readouterr()
    gh.answers = [[_run(3, app=ACTIONS, name="test", conclusion="failure")]]
    assert main(["-C", str(ci), "merge-check", "--base", "origin/main"]) == 1
    assert "required evidence 'ci-tests' did not pass: conclusion failure" in \
        capsys.readouterr().out

    gh.answers = [[_run(3, app=ACTIONS, name="test")]]
    gh.polls = 0
    assert main(["-C", str(ci), "merge-check", "--base", "origin/main"]) == 0
    out = capsys.readouterr().out
    assert "evidence ci-tests: pass" in out
    assert f"accepted from the GitHub Actions app on the team's word: {why}" in out

    gh.polls = 0
    assert main(["-C", str(ci), "merge-check", "--base", "origin/main", "--json"]) == 0
    info = json.loads(capsys.readouterr().out)
    [ev] = info["evidence"]
    assert ev["bound"] == {"commit": SHA} and ev["check"]["app_slug"] == "github-actions"
    assert ev["trust"] == {"actions_app": why}
    assert TOKEN not in json.dumps(info) and "SECRET-OUTPUT" not in json.dumps(info)


def test_validate_reports_pac_092(repo, capsys):
    from keelspec.cli import main
    _require(repo, "    - id: ci-tests\n      kind: github_check\n      name: test\n"
                   f"      app_id: {G.ACTIONS_APP_ID}\n", "ci-tests")
    assert main(["-C", str(repo), "validate"]) == 1
    out = capsys.readouterr()
    assert "PAC-092" in out.out + out.err
