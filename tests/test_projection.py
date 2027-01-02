"""FEAT-response-projection: a caller names the result fields it needs, gets nothing
else, and redaction still applies to what remains.

The module is tested directly, then through ``keelspec gateway`` (the pet store's
in-process tool servers) and ``keelspec run`` (the payments example, with a scripted
router). Nothing here calls a model.
"""
# ruff: noqa: F811  (the shared fixtures from test_gateway and test_runtime are parameters here)
from __future__ import annotations

import json

import pytest

from keelspec.runtime import projection as P
from keelspec.runtime import records

RESULT = {
    "customer": {"id": "C-1", "name": "Ada", "email": "ada@example.com"},
    "items": [{"sku": "A", "amount_minor": 500, "note": "gift"},
              {"sku": "B", "amount_minor": 250}],
    "total_minor": 750,
}


def _ask(*paths):
    return P.Request(list(paths))


# ── the projection itself ────────────────────────────────────────────────────
def test_it_keeps_the_paths_asked_for_and_drops_the_rest():
    kept, note = P.project(RESULT, _ask("customer.id", "items[].amount_minor"))
    assert kept == {"customer": {"id": "C-1"},
                    "items": [{"amount_minor": 500}, {"amount_minor": 250}]}
    assert note == {"fields": 2}


def test_lists_are_crossed_with_or_without_brackets_and_star_matches_keys():
    a, _ = P.project(RESULT, _ask("items[].sku"))
    b, _ = P.project(RESULT, _ask("items.sku"))
    c, _ = P.project(RESULT, _ask("items.*.sku"))
    assert a == b == c == {"items": [{"sku": "A"}, {"sku": "B"}]}
    d, _ = P.project({"by_id": {"x": {"n": 1, "m": 2}, "y": {"n": 3}}}, _ask("by_id.*.n"))
    assert d == {"by_id": {"x": {"n": 1}, "y": {"n": 3}}}


def test_a_parent_path_keeps_everything_below_it():
    kept, _ = P.project(RESULT, _ask("customer", "customer.id"))
    assert kept["customer"] == RESULT["customer"]


def test_a_top_level_list_is_projected_per_element():
    kept, _ = P.project([{"a": 1, "b": 2}, {"a": 3}], _ask("a"))
    assert kept == [{"a": 1}, {"a": 3}]


def test_paths_that_match_nothing_are_reported_not_fatal():
    kept, note = P.project(RESULT, _ask("customer.id", "customer.phone", "nope"))
    assert kept == {"customer": {"id": "C-1"}}
    assert note == {"fields": 3, "not_found": ["customer.phone", "nope"]}
    # A path through a scalar matches nothing either.
    _, note = P.project(RESULT, _ask("total_minor.x"))
    assert note["not_found"] == ["total_minor.x"]


def test_without_fields_the_result_is_unchanged():
    kept, note = P.project(RESULT, P.Request())
    assert kept is RESULT and note is None


def test_a_result_that_is_not_json_is_returned_whole_with_a_note():
    kept, note = P.project("plain text", _ask("a"))
    assert kept == "plain text" and "not JSON" in note["ignored"]


def test_the_result_is_a_copy():
    kept, _ = P.project(RESULT, _ask("customer"))
    kept["customer"]["id"] = "changed"
    assert RESULT["customer"]["id"] == "C-1"


# ── the argument ─────────────────────────────────────────────────────────────
OP = {"name": "get_order", "input_schema": {"type": "object", "properties": {
    "order_id": {"type": "string"}}, "required": ["order_id"]}}


def test_the_schema_offers_fields_without_changing_the_tool_file():
    schema = P.offered_schema(OP)
    assert schema["properties"]["_fields"]["type"] == "array"
    assert schema["required"] == ["order_id"]
    assert "_fields" not in OP["input_schema"]["properties"]


def test_projection_false_offers_no_fields_and_strips_a_stray_one():
    op = {**OP, "projection": False}
    assert "_fields" not in P.offered_schema(op)["properties"]
    args, req = P.split(op, {"order_id": "1", "_fields": ["a"]})
    assert args == {"order_id": "1"} and not req.asked and "whole" in req.note
    kept, note = P.project(RESULT, req)
    assert kept is RESULT and "whole" in note["ignored"]


def test_a_tool_that_declares_its_own_fields_argument_keeps_it():
    op = {"name": "search", "input_schema": {"type": "object", "properties": {
        "_fields": {"type": "string"}}}}
    assert P.offered_schema(op)["properties"]["_fields"] == {"type": "string"}
    args, req = P.split(op, {"_fields": "title"})
    assert args == {"_fields": "title"} and not req.asked


def test_split_takes_fields_out_and_checks_it():
    args, req = P.split(OP, {"order_id": "1", "_fields": ["a.b", " a.b ", ""]})
    assert args == {"order_id": "1"} and req.paths == ["a.b"]
    _, req = P.split(OP, {"_fields": "a"})
    assert req.paths == ["a"]
    _, req = P.split(OP, {"_fields": None})
    assert not req.asked and not req.error
    for bad in ({"a": 1}, [1, 2], 7):
        assert P.split(OP, {"_fields": bad})[1].error
    assert P.split(OP, {"_fields": ["x"] * 0 + [f"p{i}" for i in range(101)]})[1].error
    assert P.split(OP, {"_fields": ["x" * 201]})[1].error


def test_narrow_reports_counts_and_sizes_only():
    _, _, stats = P.narrow(RESULT, _ask("customer.id"))
    assert stats == {"projection_fields": 1, "result_bytes": P.size(RESULT),
                     "projected_bytes": P.size({"customer": {"id": "C-1"}})}
    assert P.narrow(RESULT, P.Request())[2] == {}


# ── through the gateway ──────────────────────────────────────────────────────
pytest.importorskip("mcp")

from test_gateway import ADOPT, FILE, _key, _sign, gw, shelter, shop  # noqa: F401


class Spy:
    """Records the arguments that reach the tool server."""

    def __init__(self, inner):
        self.inner, self.seen = inner, []

    def call(self, tool, operation, args):
        self.seen.append(dict(args))
        return self.inner.call(tool, operation, args)

    def __getattr__(self, name):
        return getattr(self.inner, name)


def test_the_gateway_offers_fields_on_every_operation(gw):
    for tool in gw.tools():
        assert "_fields" in tool["input_schema"]["properties"], tool["name"]


def test_the_gateway_projects_and_the_server_never_sees_fields(gw, shop):
    gw.executor = Spy(gw.executor)
    out = gw.call("TOOL-catalog__list_pets", {"_fields": ["[].name", "pet_id", "colour"]})
    assert out["status"] == "ok"
    assert all(set(p) <= {"name", "pet_id"} for p in out["data"]) and out["data"]
    assert out["projection"] == {"fields": 3, "not_found": ["colour"]}
    assert gw.executor.seen == [{}]
    rec = records.read(shop, gw.run_id)
    step = rec.steps[-1]
    assert step.kind == "tool" and step.projection_fields == 3
    assert step.result_bytes > step.projected_bytes > 0
    text = json.dumps(rec.to_dict())
    assert "colour" not in text and "pet_id" not in text
    assert records.schema_problems(json.loads(
        (records.run_dir(shop, gw.run_id) / "run.json").read_text())) == []


def test_without_fields_the_gateway_answers_as_before(gw, shop):
    out = gw.call("TOOL-catalog__get_pet", {"pet_id": "P-102"})
    assert "projection" not in out and out["data"]["description"]
    assert records.read(shop, gw.run_id).steps[-1].projection_fields is None


def test_asking_for_a_field_never_returns_it_unredacted(gw, shop):
    call = {**ADOPT, "_fields": ["adopter.email", "pet_id"]}
    assert gw.call("TOOL-adoptions__record_adoption", call)["status"] == \
        "awaiting_approval"
    _sign(shop, 1)
    ran = gw.call("TOOL-adoptions__record_adoption", call)
    assert ran["status"] == "ok"
    assert ran["data"]["adopter"] == {"email": "[REDACTED:pii]"}
    assert "sam@example.com" not in json.dumps(ran)


def test_an_approval_matches_the_same_call_with_or_without_fields(gw, shop):
    gw.call("TOOL-adoptions__record_adoption", ADOPT)
    _sign(shop, 1)
    ran = gw.call("TOOL-adoptions__record_adoption", {**ADOPT, "_fields": ["pet_id"]})
    assert ran["status"] == "ok" and ran["approval"] == f"{FILE}/1"
    assert set(ran["data"]) == {"pet_id"}


def test_the_policy_decides_on_the_real_arguments(gw):
    out = gw.call("TOOL-adoptions__refund_fee", {"adoption_id": "A-1", "_fields": ["x"]})
    assert out["status"] == "denied"
    assert shelter.CALLS == []


def test_a_malformed_fields_is_refused_before_anything_runs(gw, shop):
    out = gw.call("TOOL-catalog__get_pet", {"pet_id": "P-102", "_fields": {"a": 1}})
    assert out["status"] == "refused" and "_fields" in out["reason"]
    assert shelter.CALLS == []
    assert records.read(shop, gw.run_id).steps[-1].outcome == "refused"


def test_projection_false_in_the_tool_file_is_honoured(gw):
    spec = next(o for o in gw.ap.tools["TOOL-catalog"]["operations"]
                if o["name"] == "get_pet")
    spec["projection"] = False
    tools = {t["name"]: t for t in gw.tools()}
    assert "_fields" not in tools["TOOL-catalog__get_pet"]["input_schema"]["properties"]
    out = gw.call("TOOL-catalog__get_pet", {"pet_id": "P-102", "_fields": ["name"]})
    assert out["status"] == "ok" and out["data"]["description"]
    assert "whole" in out["projection"]["ignored"]


def test_projection_runs_before_the_size_limit(gw):
    gw.ap.tools["TOOL-catalog"]["max_result_bytes"] = 200
    assert gw.call("TOOL-catalog__list_pets", {}).get("truncated")
    out = gw.call("TOOL-catalog__list_pets", {"_fields": ["pet_id"]})
    assert not out.get("truncated") and out["data"][0] == {"pet_id": "P-101"}


# ── through keelspec run ─────────────────────────────────────────────────────
from test_runtime import FakeRouter, _run, call, project  # noqa: F401


def test_keelspec_run_offers_fields_from_the_same_code(project):
    fake = FakeRouter({"content": "ok"})
    _run(project, fake)
    tools = fake.bodies()[0]["tools"]
    assert tools and all("_fields" in t["function"]["parameters"]["properties"]
                         for t in tools)


def test_keelspec_run_projects_a_result_and_records_only_counts(project):
    fake = FakeRouter(call("TOOL-iso20022-parser", "explain_status",
                           {"code": "AC04", "_fields": ["code", "zebra-path-1"]}),
                      {"content": "done"})
    rec = _run(project, fake).record
    tool_msg = next(m for m in fake.bodies()[1]["messages"] if m["role"] == "tool")
    body = json.loads(tool_msg["content"])
    assert body["projection"] == {"fields": 2, "not_found": ["zebra-path-1"]}
    assert set(body["data"]) <= {"code"}
    step = next(s for s in rec.steps if s.kind == "tool")
    assert step.outcome == "ok" and step.projection_fields == 2
    assert step.result_bytes >= step.projected_bytes
    run_json = (records.run_dir(project, rec.run_id) / "run.json").read_text()
    assert "zebra-path-1" not in run_json
    assert records.schema_problems(json.loads(run_json)) == []


def test_keelspec_run_refuses_a_malformed_fields_and_goes_on(project):
    fake = FakeRouter(call("TOOL-iso20022-parser", "explain_status",
                           {"code": "AC04", "_fields": 5}),
                      {"content": "done"})
    rec = _run(project, fake).record
    assert rec.outcome == "completed"
    assert [(s.kind, s.outcome) for s in rec.steps][:2] == [("model", "ok"),
                                                            ("policy", "refused")]
    assert not any(s.kind == "tool" for s in rec.steps)


# ── the gate ─────────────────────────────────────────────────────────────────
from test_approval_summary import _codes, _set, pets  # noqa: F401


def test_projection_must_be_true_or_false(pets):
    found = _codes(_set(pets, projection="no"), "PAC-030")
    assert found and "projection" in found[0].message
    assert not _codes(_set(pets, projection=False), "PAC-030")
