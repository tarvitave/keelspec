"""FEAT-approval-summary: an approval request shows the arguments the tool's owner
lists in ``approval_summary``, masked by the agent's redact policies, and nothing else.

The summary itself is tested here; the run and gateway paths are covered end to end
in test_runtime.py and test_gateway.py, and once more below through their files.
"""
from __future__ import annotations

import json
import pathlib
import shutil

import pytest
import yaml

from keelspec.cli import main
from keelspec.config import load_config
from keelspec.engine import build, parse_frontmatter, validate
from keelspec.runtime import approvals

REPO = pathlib.Path(__file__).resolve().parent.parent
PAYMENTS = REPO / "examples" / "payments-exceptions"
PETS = REPO / "examples" / "pet-store"

TOOL = {
    "id": "TOOL-adoptions",
    "data_classes": ["pii", "financial"],
    "operations": [{
        "name": "record_adoption",
        "side_effects": "money",
        "input_schema": {"type": "object", "properties": {
            "pet_id": {"type": "string"},
            "adopter_name": {"type": "string"},
            "adopter_email": {"type": "string"},
            "fee": {"type": "integer"},
            "note": {"type": "string"},
            "tags": {"type": "array"},
        }},
        "input_fields": {"adopter_name": "pii", "adopter_email": "pii"},
        "approval_summary": ["pet_id", "adopter_name", "fee", "note", "tags"],
    }],
}


def _summary(args, redact=()):
    return approvals.summarize(TOOL, "record_adoption", args, redact)


# ── what the approver sees ───────────────────────────────────────────────────
def test_a_listed_argument_is_shown_and_an_unlisted_one_is_named_not_shown():
    out = _summary({"pet_id": "P-7", "adopter_email": "sam@example.com", "fee": 4500})
    assert out["shown"] == {"pet_id": "P-7", "fee": 4500}
    assert out["not_shown"] == ["adopter_email"]
    assert "sam@example.com" not in json.dumps(out)


def test_a_listed_argument_a_redact_policy_covers_is_masked():
    out = _summary({"pet_id": "P-7", "adopter_name": "Sam Lee"}, redact=["pii"])
    assert out["shown"]["adopter_name"] == "[REDACTED:pii]"
    assert "Sam Lee" not in json.dumps(out)
    # Without a redact policy for the class, the listed value shows.
    assert _summary({"adopter_name": "Sam Lee"})["shown"]["adopter_name"] == "Sam Lee"


def test_a_long_string_is_cut_to_80_and_marked():
    out = _summary({"note": "x" * 200})
    assert out["shown"]["note"] == "x" * approvals.SUMMARY_CUT == "x" * 80
    assert out["cut"] == ["note"]
    assert "(cut)" in approvals.summary_text(out)


def test_an_absent_argument_is_absent_never_empty():
    out = _summary({"pet_id": "P-7"})
    assert set(out["absent"]) == {"adopter_name", "fee", "note", "tags"}
    assert "fee" not in out["shown"]
    assert "fee absent" in approvals.summary_text(out)


def test_a_value_that_is_not_a_scalar_is_not_shown():
    out = _summary({"pet_id": "P-7", "tags": ["a", "b"]})
    assert "tags" not in out["shown"] and "tags" in out["not_shown"]


def test_an_operation_with_no_list_shows_nothing():
    bare = {"id": "TOOL-x", "operations": [{"name": "op", "input_schema": {}}]}
    assert approvals.summarize(bare, "op", {"secret": "s"}) is None
    assert approvals.summary_text(None) == ""


def test_the_text_line_for_people():
    out = _summary({"pet_id": "P-7", "adopter_email": "e", "fee": 4500, "adopter_name": "n",
                    "note": "hi", "tags": []}, redact=["pii"])
    assert approvals.summary_text(out) == (
        'pet_id=P-7, adopter_name=[REDACTED:pii], fee=4500, note=hi; '
        'not shown: tags, adopter_email')


# ── sealed when written ──────────────────────────────────────────────────────
def _request(root, summary):
    approvals.request(root, "RUN-1", "AGENT-a", 1, "TOOL-adoptions", "record_adoption",
                      ["POL-a"], ["shelter-manager"], summary)


def test_an_edited_summary_is_not_approved(tmp_path, monkeypatch):
    monkeypatch.delenv(approvals.KEY_ENV, raising=False)
    _request(tmp_path, _summary({"pet_id": "P-7", "fee": 4500}))
    data = approvals.read(tmp_path, "RUN-1")
    data["requests"][0]["summary"]["shown"]["fee"] = 45
    approvals.write(tmp_path, "RUN-1", data)
    with pytest.raises(ValueError, match="does not match"):
        approvals.approve(tmp_path, "RUN-1", 1, "Dana")
    assert approvals.read(tmp_path, "RUN-1")["requests"][0]["status"] == "pending"


def test_a_summary_moved_to_another_request_is_not_approved(tmp_path, monkeypatch):
    monkeypatch.delenv(approvals.KEY_ENV, raising=False)
    _request(tmp_path, _summary({"pet_id": "P-7"}))
    data = approvals.read(tmp_path, "RUN-1")
    data["requests"][0]["operation"] = "refund_fee"
    approvals.write(tmp_path, "RUN-1", data)
    with pytest.raises(ValueError):
        approvals.approve(tmp_path, "RUN-1", 1, "Dana")


def test_a_removed_digest_is_not_approved(tmp_path, monkeypatch):
    monkeypatch.delenv(approvals.KEY_ENV, raising=False)
    _request(tmp_path, _summary({"pet_id": "P-7"}))
    data = approvals.read(tmp_path, "RUN-1")
    del data["requests"][0]["summary_digest"]
    approvals.write(tmp_path, "RUN-1", data)
    with pytest.raises(ValueError):
        approvals.approve(tmp_path, "RUN-1", 1, "Dana")


def test_without_the_key_a_summary_is_not_approved(tmp_path, monkeypatch):
    monkeypatch.delenv(approvals.KEY_ENV, raising=False)
    _request(tmp_path, _summary({"pet_id": "P-7"}))
    approvals.key_path(tmp_path).unlink()
    with pytest.raises(ValueError, match="no approvals key"):
        approvals.approve(tmp_path, "RUN-1", 1, "Dana")


def test_an_untouched_summary_is_approved_and_a_request_without_one_still_works(
        tmp_path, monkeypatch):
    monkeypatch.delenv(approvals.KEY_ENV, raising=False)
    _request(tmp_path, _summary({"pet_id": "P-7"}))
    assert approvals.approve(tmp_path, "RUN-1", 1, "Dana")["status"] == "approved"
    approvals.request(tmp_path, "RUN-2", "AGENT-a", 1, "TOOL-x", "op", [], [])
    assert "summary" not in approvals.read(tmp_path, "RUN-2")["requests"][0]
    assert approvals.approve(tmp_path, "RUN-2", 1, "Dana")["status"] == "approved"


def test_approvals_list_prints_the_summary(pets, monkeypatch, capsys):
    monkeypatch.delenv(approvals.KEY_ENV, raising=False)
    _request(pets, _summary({"pet_id": "P-7", "adopter_email": "e"}))
    assert main(["-C", str(pets), "approvals", "list"]) == 0
    out = capsys.readouterr().out
    assert "arguments: pet_id=P-7" in out and "not shown: adopter_email" in out


# ── the gate: PAC-093 and PAC-094 ────────────────────────────────────────────
@pytest.fixture()
def pets(tmp_path) -> pathlib.Path:
    root = tmp_path / "pets"
    shutil.copytree(PETS, root, ignore=shutil.ignore_patterns(
        "__pycache__", ".keelspec", ".pytest_cache"))
    return root


def _set(root, **op_fields):
    path = root / "product" / "tools" / "TOOL-adoptions.md"
    meta, body = parse_frontmatter(path)
    op = next(o for o in meta["operations"] if o["name"] == "record_adoption")
    for key, value in op_fields.items():
        if value is None:
            op.pop(key, None)
        else:
            op[key] = value
    path.write_text("---\n" + yaml.safe_dump(meta, sort_keys=False) + "---\n" + body + "\n",
                    encoding="utf-8")
    cfg = load_config(root / "product.config.yaml")
    build(cfg, root)
    return validate(cfg, root)


def _codes(report, code):
    return [d for d in report.diagnostics if d.code == code]


def test_the_examples_list_what_their_approvers_see():
    for root in (PAYMENTS, PETS):
        cfg = load_config(root / "product.config.yaml")
        assert validate(cfg, root).diagnostics == []


@pytest.mark.parametrize("fields, words", [
    ({"approval_summary": ["species"]}, "does not declare"),
    ({"approval_summary": "pet_id"}, "must be a list"),
    ({"input_fields": {"species": "pii"}}, "does not declare"),
    ({"input_fields": {"adopter_name": "health"}}, "not one of the tool's data_classes"),
    ({"input_fields": ["adopter_name"]}, "must map"),
])
def test_pac093_a_malformed_list_or_tag(pets, fields, words):
    found = _codes(_set(pets, **fields), "PAC-093")
    assert found and words in found[0].message and found[0].severity == "error"
    assert "TOOL-adoptions.record_adoption" in found[0].message


def test_pac093_a_listed_argument_that_is_not_a_scalar(pets):
    path = pets / "product" / "tools" / "TOOL-adoptions.md"
    meta, _ = parse_frontmatter(path)
    op = next(o for o in meta["operations"] if o["name"] == "record_adoption")
    props = {**op["input_schema"]["properties"], "extras": {"type": "object"}}
    found = _codes(_set(pets, input_schema={**op["input_schema"], "properties": props},
                        approval_summary=["pet_id", "extras"]), "PAC-093")
    assert found and "not a string, integer, number, boolean or enum" in found[0].message


def test_an_enum_may_be_listed(pets):
    path = pets / "product" / "tools" / "TOOL-adoptions.md"
    meta, _ = parse_frontmatter(path)
    op = next(o for o in meta["operations"] if o["name"] == "record_adoption")
    props = {**op["input_schema"]["properties"], "size": {"enum": ["s", "m", "l"]}}
    report = _set(pets, input_schema={**op["input_schema"], "properties": props},
                  approval_summary=["pet_id", "size"])
    assert _codes(report, "PAC-093") == []


def test_pac094_a_money_approval_with_nothing_to_see_is_a_warning(pets):
    report = _set(pets, approval_summary=None)
    [found] = _codes(report, "PAC-094")
    assert found.severity == "warning" and found.value == "TOOL-adoptions.record_adoption"
    assert report.errors == []
