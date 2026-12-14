"""The line reads what a feature already names before it asks anybody anything.

Found on the first real line run in agentic-payments-gateway: a light-tier feature
with status building, passing tests and three files in links.code was stopped by
twenty questions, most of them settled by those files. Understand never read them,
Disambiguate never saw them, and a governing decision reached the brief as a bare
number.

The model's judgement cannot be tested here. What can be, and is: that the text
reaches the stations that need it, that an answer recorded as assumed does not
block, that a question left open still does, and that the gate says where its
questions came from.
"""
from __future__ import annotations

import json
import pathlib
from typing import ClassVar

import pytest
import yaml

from keelspec import orchestration
from keelspec.config import Config
from keelspec.context import gather
from keelspec.orchestration import (
    DISAMBIGUATION_SCHEMA,
    Orchestrator,
    RunReport,
    StubRunner,
    write_questions,
)

EPISODES = "EPISODES = ['onboarding', 'refunds', 'disputes']"


# ── a project whose feature names code and a decision ────────────────────────
def _project(tmp_path: pathlib.Path, code: str, *, context: bool = True,
             budget: int | None = None) -> pathlib.Path:
    delivery: dict = {}
    if context:
        delivery["context"] = {"files": ["links.code", "links.spec"],
                               "records": ["governed_by"]}
        if budget is not None:
            delivery["context"]["budget"] = budget
    (tmp_path / "product.config.yaml").write_text(yaml.safe_dump({
        "types": [
            {"name": "features", "dir": "features",
             "fields": ["title", "status", "links", "governed_by"]},
            {"name": "decisions", "dir": "decisions", "id_matches_filename": False,
             "fields": ["title", "status"]},
            {"name": "specs", "dir": "specs", "fields": ["title"]},
        ],
        **({"delivery": delivery} if delivery else {}),
    }), encoding="utf-8")
    product = tmp_path / "product"
    for d in ("features", "decisions", "specs"):
        (product / d).mkdir(parents=True)
    (product / "features" / "demo-scripts.md").write_text(
        "---\nid: demo-scripts\ntitle: Demo scripts\nstatus: building\n"
        "governed_by: [16]\n"
        "links:\n  spec: specs/demo-scripts.md\n  code:\n    - gateway/demoplan.py\n"
        "    - gateway/missing.py\n"
        "---\nWhy: demos.\n", encoding="utf-8")
    (product / "decisions" / "0016-demo-pages-are-not-indexed.md").write_text(
        "---\nid: 16\ntitle: Demo pages are not indexed\nstatus: accepted\n---\n"
        "The demo page sends noindex and is left out of the sitemap.\n",
        encoding="utf-8")
    (product / "specs" / "demo-scripts.md").write_text(
        "---\nid: demo-scripts\ntitle: Demo scripts\n---\nAnonymous requests "
        "redirect to sign-in.\n", encoding="utf-8")
    (tmp_path / "gateway").mkdir()
    (tmp_path / "gateway" / "demoplan.py").write_text(code, encoding="utf-8")
    return tmp_path


def _load(root: pathlib.Path):
    from keelspec import engine
    from keelspec.config import load_config
    config = load_config(root / "product.config.yaml")
    bundle = engine.load(config, root)
    feature = next(r for r in bundle["features"] if r["id"] == "demo-scripts")
    return config, bundle, feature


class ReadingRunner(StubRunner):
    """Answers the episodes question only if the code that settles it is in front
    of it -- which is the whole property under test, made deterministic."""

    prompts: ClassVar[dict[str, str]] = {}

    def run(self, station, prompt, schema=None):
        ReadingRunner.prompts[station.id] = prompt
        if schema is DISAMBIGUATION_SCHEMA:
            if EPISODES in prompt:
                return {"questions": [], "assumed": [{
                    "question": "Which episodes are there?",
                    "answer": "a fixed list of three", "from": "gateway/demoplan.py"}]}
            return {"questions": [{"id": "q1", "dimension": "episodes",
                                   "question": "Which episodes are there?",
                                   "severity": "blocking", "source": "spec"}]}
        return super().run(station, prompt, schema)


@pytest.fixture
def reading(monkeypatch):
    ReadingRunner.prompts = {}
    monkeypatch.setattr(orchestration, "StubRunner", ReadingRunner)
    return ReadingRunner


# ── gather ───────────────────────────────────────────────────────────────────
def test_it_reads_the_files_and_the_records_a_feature_names(tmp_path):
    config, bundle, feature = _load(_project(tmp_path, EPISODES))
    got = gather(config, bundle, feature, tmp_path)

    assert EPISODES in got.text
    assert "Anonymous requests redirect to sign-in." in got.text       # links.spec
    assert "sends noindex" in got.text                                  # governed_by: 16
    assert [f["what"] for f in got.files] == ["gateway/demoplan.py",
                                              "product/specs/demo-scripts.md"]
    assert [r["what"] for r in got.records] == ["governed_by: 16"]


def test_a_named_file_that_is_not_there_is_listed_not_ignored(tmp_path):
    config, bundle, feature = _load(_project(tmp_path, EPISODES))
    got = gather(config, bundle, feature, tmp_path)
    assert {"what": "links.code: gateway/missing.py",
            "why": "not a file inside the repository"} in got.omitted
    assert "gateway/missing.py" in got.text          # the stations are told too


def test_without_a_declaration_it_reads_nothing(tmp_path):
    """The engine knows no field names: no delivery.context, no reading."""
    config, bundle, feature = _load(_project(tmp_path, EPISODES, context=False))
    got = gather(config, bundle, feature, tmp_path)
    assert got.text == "" and not got.read_anything


def test_a_path_out_of_the_repository_is_refused(tmp_path):
    outside = tmp_path / "secret.txt"
    outside.write_text("do not read", encoding="utf-8")
    (tmp_path / "repo").mkdir()
    root = _project(tmp_path / "repo", EPISODES)
    cfg = Config.model_validate({"types": [], "delivery": {"context": {
        "files": ["links.code"]}}})
    got = gather(cfg, {}, {"links": {"code": ["../secret.txt", str(outside)]}}, root)
    assert "do not read" not in got.text
    assert not got.files and len(got.omitted) == 2


def test_a_binary_file_is_not_read(tmp_path):
    root = _project(tmp_path, EPISODES)
    (root / "gateway" / "logo.png").write_bytes(b"\x89PNG\x00\x00binary")
    cfg = Config.model_validate({"types": [], "delivery": {"context": {
        "files": ["code"]}}})
    got = gather(cfg, {}, {"code": "gateway/logo.png"}, root)
    assert got.omitted == [{"what": "gateway/logo.png", "why": "not text"}]


def test_the_budget_cuts_visibly_and_records_go_first(tmp_path):
    """A governing record is short and settles more than any file, so it is the
    last thing to fall off the end; what does not fit is said, not dropped."""
    root = _project(tmp_path, "x = 1\n" * 2000, budget=120)
    config, bundle, feature = _load(root)
    got = gather(config, bundle, feature, root)
    assert got.records and got.records[0]["truncated"] is False
    assert any(f["truncated"] for f in got.files) or any(
        o["why"] == "over the budget" for o in got.omitted)
    assert sum(e["chars"] for e in got.files + got.records) <= 120


# ── the orchestrator ─────────────────────────────────────────────────────────
def test_the_context_reaches_understand_and_disambiguate_directly():
    """Disambiguate gets it first-hand: Understand's summary may drop the line
    that settles the question."""
    seen: dict[str, str] = {}

    class Capture(StubRunner):
        def run(self, station, prompt, schema=None):
            seen[station.id] = prompt
            return super().run(station, prompt, schema)

    Orchestrator(Capture(), context="## What this artifact already names\nMARK").run("F")
    assert "MARK" in seen["ST-01"] and "MARK" in seen["ST-02"]
    assert "MARK" not in seen["ST-06"]            # Verify judges the diff, not this


def test_an_assumed_answer_does_not_block_and_is_handed_to_design():
    assumed = [{"question": "Which episodes?", "answer": "three, fixed",
                "from": "gateway/demoplan.py"}]
    seen: dict[str, str] = {}

    class Capture(StubRunner):
        def run(self, station, prompt, schema=None):
            seen[station.id] = prompt
            return super().run(station, prompt, schema)

    report = Orchestrator(Capture(assumed=assumed)).run("F")
    assert report.status == "proposed"
    assert report.assumed == assumed
    assert "three, fixed (from gateway/demoplan.py)" in seen["ST-03"]


def test_an_advisory_question_is_recorded_and_does_not_block():
    q = [{"id": "q1", "dimension": "copy", "question": "Tone? Default: plain.",
          "severity": "advisory", "source": "spec"}]
    report = Orchestrator(StubRunner(questions=q)).run("F")
    assert report.status == "proposed"
    assert report.advisory == q and report.disambiguation == []


def test_a_question_with_no_severity_still_blocks():
    """Leaving severity out is not saying the question can wait."""
    q = [{"id": "q1", "dimension": "window", "question": "From when?"}]
    report = Orchestrator(StubRunner(questions=q)).run("F")
    assert report.status == "blocked"
    assert report.disambiguation == q


# ── end to end: proposal 4 ───────────────────────────────────────────────────
def test_linked_code_that_answers_a_question_keeps_it_closed(tmp_path, reading, capsys):
    from keelspec.cli import main
    root = _project(tmp_path, EPISODES)

    assert main(["-C", str(root), "orchestrate", "demo-scripts", "--dry-run"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "proposed"
    assert report["assumed"][0]["from"] == "gateway/demoplan.py"
    assert "sends noindex" in reading.prompts["ST-02"]      # the decision, not "16"
    assert report["context"]["files"][0]["what"] == "gateway/demoplan.py"
    assert "text" not in json.dumps(report["context"])      # sizes, never content
    assert not (root / ".keelspec" / "disambiguations" / "demo-scripts.json").exists()


def test_linked_code_that_does_not_answer_it_still_blocks(tmp_path, reading, capsys):
    from keelspec.cli import main
    root = _project(tmp_path, "def plan():\n    return load_from_somewhere()\n")

    assert main(["-C", str(root), "orchestrate", "demo-scripts", "--dry-run"]) == 1
    captured = capsys.readouterr()
    report = json.loads(captured.out)
    assert report["status"] == "blocked"
    assert [q["dimension"] for q in report["disambiguation"]] == ["episodes"]
    assert "1 open question(s): 1 from the spec alone, 0 raised by the code." \
        in captured.err


# ── proposal 5: the gate says where its questions came from ─────────────────
def test_the_gate_counts_spec_against_code_and_names_a_missing_declaration():
    report = RunReport(feature="F", disambiguation=[
        {"question": "a", "source": "spec"}, {"question": "b"},
        {"question": "c", "source": "code"}],
        assumed=[{"question": "d", "answer": "e", "from": "x.py"}],
        advisory=[{"question": "f", "severity": "advisory"}])
    line = report.gate_summary()
    assert line.startswith("3 open question(s): 2 from the spec alone, 1 raised by the code.")
    assert "1 settled by what the artifact names" in line
    assert "1 advisory, not blocking" in line
    assert "declare delivery.context" in line          # nothing was read

    report.context = {"files": [{"what": "x.py", "chars": 10, "truncated": False}]}
    assert "declare delivery.context" not in report.gate_summary()


def test_the_gate_file_shows_assumptions_without_asking_for_answers(tmp_path):
    path = write_questions(
        tmp_path, "F", [{"id": "q1", "dimension": "d", "question": "?"}],
        advisory=[{"dimension": "tone", "question": "Default: plain."}],
        assumed=[{"question": "Episodes?", "answer": "three", "from": "x.py"}])
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert [q["id"] for q in payload["questions"]] == ["q1"]      # only these block
    assert payload["assumed"] == [{"question": "Episodes?", "answer": "three",
                                   "from": "x.py"}]
    assert "answer" not in payload["advisory"][0]
