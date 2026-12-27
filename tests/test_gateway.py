"""FEAT-mcp-policy-gateway: ``keelspec gateway`` puts an agent's policies in front of
its tools, for an agent built in any framework.

The pet store example's own tool servers run in-process, and their ``CALLS`` log
shows what reached them. The front desk (``examples/pet-store/front_desk.py``) is the
agent written without KeelSpec's runtime. Nothing here calls a model.
"""
from __future__ import annotations

import asyncio
import json
import pathlib
import shutil
import socket
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest

pytest.importorskip("mcp")

from keelspec.config import load_config
from keelspec.runtime import approvals, records
from keelspec.runtime import gateway as G
from keelspec.runtime.bundle import load_bundle
from keelspec.runtime.fixtures import ToolError
from keelspec.runtime.mcp_client import MCPExecutor, ToolDrift

EXAMPLE = pathlib.Path(__file__).resolve().parent.parent / "examples" / "pet-store"
sys.path.insert(0, str(EXAMPLE))
import front_desk
from shelter_server import server as shelter

AGENT = "AGENT-adoption-helper"
FILE = "gateway-AGENT-adoption-helper"
ADOPT = {"pet_id": "P-101", "adopter_name": "Sam Lee", "adopter_email": "sam@example.com"}


class Clock:
    def __init__(self):
        self.now = 1_798_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    """The gateways here are given b"test-key"; approving checks a request's summary
    with the key the process finds, so it must find the same one."""
    monkeypatch.setenv(G.KEY_ENV, "test-key")


@pytest.fixture
def shop(tmp_path):
    """A fresh copy of the pet store, its servers reset."""
    root = tmp_path / "pet-store"
    shutil.copytree(EXAMPLE, root, ignore=shutil.ignore_patterns(
        "__pycache__", ".keelspec", ".pytest_cache"))
    from petstore import catalog
    from petstore.adoptions import Adoptions
    shelter._pets = catalog.load()
    shelter._adoptions = Adoptions(shelter._pets)
    shelter._notes.clear()
    shelter.CALLS.clear()
    return root


def _executor():
    return MCPExecutor(connect=lambda t: shelter.SERVERS[t["id"].removeprefix("TOOL-")])


def _gateway(root, executor=None, **kw) -> G.Gateway:
    config = load_config(root / "product.config.yaml")
    bundle, provenance = load_bundle(config, root)
    return G.Gateway(root, bundle, provenance, AGENT, executor or _executor(),
                     key=b"test-key", **kw)


@pytest.fixture
def gw(shop):
    g = _gateway(shop, clock=Clock())
    yield g
    g.close()


def _sign(root, step, how="approve", by="Dana Ops"):
    return (approvals.approve if how == "approve" else approvals.reject)(root, FILE, step, by)


# ── what is offered ──────────────────────────────────────────────────────────
def test_it_offers_exactly_the_agents_operations_with_their_schemas(gw):
    tools = {t["name"]: t for t in gw.tools()}
    assert set(tools) == {"TOOL-catalog__list_pets", "TOOL-catalog__get_pet",
                          "TOOL-catalog__add_note", "TOOL-adoptions__record_adoption",
                          "TOOL-adoptions__refund_fee"}
    assert tools["TOOL-adoptions__record_adoption"]["input_schema"]["required"] == \
        ["pet_id", "adopter_name", "adopter_email"]


def test_an_undeclared_call_is_denied_and_reaches_nothing(gw):
    out = gw.call("TOOL-payments__send", {"amount": 5})
    assert out["status"] == "denied" and out["reason"].startswith("not_declared")
    assert gw.call("whatever", {})["status"] == "denied"
    assert shelter.CALLS == []


# ── decisions ────────────────────────────────────────────────────────────────
def test_an_allowed_call_runs(gw):
    out = gw.call("TOOL-catalog__get_pet", {"pet_id": "P-102"})
    assert out["status"] == "ok" and out["data"]["name"] == "Mochi"
    assert shelter.CALLS == ["get_pet"]


def test_a_denied_call_never_reaches_the_server(gw):
    out = gw.call("TOOL-adoptions__refund_fee", {"adoption_id": "A-1"})
    assert out == {"status": "denied", "tool": "TOOL-adoptions.refund_fee",
                   "reason": "denied by POL-no-refunds", "policies": ["POL-no-refunds"]}
    assert shelter.CALLS == []


def test_a_call_that_needs_approval_waits_runs_once_when_approved_and_is_masked(gw, shop):
    first = gw.call("TOOL-adoptions__record_adoption", ADOPT)
    assert first["status"] == "awaiting_approval" and first["request_id"] == f"{FILE}/1"
    assert "keelspec approvals approve gateway-AGENT-adoption-helper 1" in first["reason"]
    # Asking again before anyone decides is the same request, not a second one.
    assert gw.call("TOOL-adoptions__record_adoption", ADOPT)["request_id"] == f"{FILE}/1"
    assert shelter.CALLS == []
    [req] = approvals.all_requests(shop)
    assert req["run_id"] == FILE and req["status"] == "pending"
    assert req["digest"].startswith("hmac-sha256:")
    assert "sam@example.com" not in json.dumps(approvals.read(shop, FILE))
    # The approver sees which pet, and is told what is left out (FEAT-approval-summary).
    assert first["summary"] == req["summary"] == {
        "shown": {"pet_id": "P-101"}, "not_shown": ["adopter_email", "adopter_name"]}

    _sign(shop, 1)
    ran = gw.call("TOOL-adoptions__record_adoption", ADOPT)
    assert ran["status"] == "ok" and ran["approval"] == f"{FILE}/1"
    assert ran["data"]["adopter"] == {"name": "[REDACTED:pii]", "email": "[REDACTED:pii]"}
    assert shelter.CALLS == ["record_adoption"]
    [req] = approvals.all_requests(shop)
    assert req["status"] == "used" and req["outcome"] == "ok" and req["used_in"] == gw.run_id

    # Used once: the next identical call is a new request, and runs nothing.
    again = gw.call("TOOL-adoptions__record_adoption", ADOPT)
    assert again["status"] == "awaiting_approval" and again["request_id"] == f"{FILE}/2"
    assert shelter.CALLS == ["record_adoption"]


def test_an_approval_covers_only_the_same_arguments(gw, shop):
    gw.call("TOOL-adoptions__record_adoption", ADOPT)
    _sign(shop, 1)
    other = gw.call("TOOL-adoptions__record_adoption", {**ADOPT, "pet_id": "P-102"})
    assert other["status"] == "awaiting_approval" and other["request_id"] == f"{FILE}/2"
    assert shelter.CALLS == []
    assert gw.call("TOOL-adoptions__record_adoption", ADOPT)["status"] == "ok"


def test_an_approval_expires(shop):
    clock = Clock()
    gw = _gateway(shop, clock=clock, ttl=60)
    try:
        gw.call("TOOL-adoptions__record_adoption", ADOPT)
        _sign(shop, 1)
        signed = G._parse(approvals.read(shop, FILE)["requests"][0]["approved_at"])
        clock.now = signed + 61
        out = gw.call("TOOL-adoptions__record_adoption", ADOPT)
        assert out["status"] == "awaiting_approval" and out["request_id"] == f"{FILE}/2"
        assert approvals.read(shop, FILE)["requests"][0]["status"] == "expired"
        assert shelter.CALLS == []
    finally:
        gw.close()


def test_a_rejection_is_reported_once_then_a_new_request(gw, shop):
    gw.call("TOOL-adoptions__record_adoption", ADOPT)
    _sign(shop, 1, "reject")
    out = gw.call("TOOL-adoptions__record_adoption", ADOPT)
    assert out["status"] == "rejected" and "Dana Ops rejected" in out["reason"]
    assert gw.call("TOOL-adoptions__record_adoption", ADOPT)["request_id"] == f"{FILE}/2"
    assert shelter.CALLS == []


def test_approvals_outlive_the_session(shop):
    one = _gateway(shop)
    one.call("TOOL-adoptions__record_adoption", ADOPT)
    one.close()
    _sign(shop, 1)
    two = _gateway(shop)
    try:
        assert two.call("TOOL-adoptions__record_adoption", ADOPT)["status"] == "ok"
    finally:
        two.close()


class _Stub:
    def __init__(self, error):
        self.error, self.calls = error, []

    def call(self, tool, operation, args):
        self.calls.append(operation)
        raise self.error


def test_an_approved_call_that_times_out_is_used_unknown_and_not_retried(shop):
    stub = _Stub(TimeoutError())
    gw = _gateway(shop, executor=stub)
    try:
        gw.call("TOOL-adoptions__record_adoption", ADOPT)
        _sign(shop, 1)
        out = gw.call("TOOL-adoptions__record_adoption", ADOPT)
        assert out["status"] == "timeout" and "not retried" in out["reason"]
        assert stub.calls == ["record_adoption"]
        req = approvals.read(shop, FILE)["requests"][0]
        assert req["status"] == "used" and req["outcome"] == "unknown"
        assert gw.call("TOOL-adoptions__record_adoption", ADOPT)["status"] == \
            "awaiting_approval"
        assert stub.calls == ["record_adoption"]
    finally:
        gw.close()


def test_a_tool_error_comes_back_as_an_error(shop):
    gw = _gateway(shop, executor=_Stub(ToolError("no pet P-999")))
    try:
        out = gw.call("TOOL-catalog__get_pet", {"pet_id": "P-999"})
        assert out == {"status": "error", "tool": "TOOL-catalog.get_pet",
                       "reason": "no pet P-999"}
    finally:
        gw.close()


def test_results_pass_the_size_limit(gw):
    gw.ap.tools["TOOL-catalog"]["max_result_bytes"] = 100
    out = gw.call("TOOL-catalog__list_pets", {})
    assert out["status"] == "ok" and out["truncated"] and len(out["data"]) <= 100


# ── failing closed ───────────────────────────────────────────────────────────
def test_a_call_it_cannot_record_is_refused(gw, monkeypatch):
    def broken(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(records, "write", broken)
    out = gw.call("TOOL-catalog__get_pet", {"pet_id": "P-102"})
    assert out["status"] == "refused" and "cannot write its record" in out["reason"]
    assert shelter.CALLS == []


def test_a_call_it_cannot_decide_is_refused(gw, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("engine fault")
    monkeypatch.setattr(G, "evaluate", broken)
    out = gw.call("TOOL-catalog__get_pet", {"pet_id": "P-102"})
    assert out["status"] == "refused" and "could not be decided" in out["reason"]
    assert shelter.CALLS == []


def test_the_record_holds_no_arguments_or_results(gw, shop):
    gw.call("TOOL-catalog__get_pet", {"pet_id": "P-102"})
    gw.call("TOOL-adoptions__refund_fee", {"adoption_id": "A-77"})
    gw.call("TOOL-adoptions__record_adoption", ADOPT)
    rec = records.read(shop, gw.run_id)
    assert rec.agent_id == AGENT and rec.outcome == "running"
    text = json.dumps(rec.to_dict())
    for secret in ("Mochi", "A-77", "Sam Lee", "sam@example.com"):
        assert secret not in text
    assert [(s.kind, s.operation, s.outcome) for s in rec.steps] == [
        ("policy", "get_pet", "ok"), ("tool", "get_pet", "ok"),
        ("policy", "refund_fee", "denied"),
        ("policy", "record_adoption", "ok"), ("approval", "record_adoption", "ok")]
    gw.close()
    assert records.read(shop, gw.run_id).outcome == "completed"


def test_the_digest_is_keyed_and_canonical():
    a = G.digest(b"k1", "TOOL-x", "op", {"b": 1, "a": [1, 2]})
    assert a == G.digest(b"k1", "TOOL-x", "op", {"a": [1, 2], "b": 1})
    assert a != G.digest(b"k2", "TOOL-x", "op", {"a": [1, 2], "b": 1})
    assert a != G.digest(b"k1", "TOOL-x", "op", {"a": [1, 2], "b": 2})


def test_the_key_file_is_made_once(tmp_path, monkeypatch):
    monkeypatch.delenv(G.KEY_ENV, raising=False)
    first = G.load_key(tmp_path)
    assert len(first) == 64 and G.load_key(tmp_path) == first
    monkeypatch.setenv(G.KEY_ENV, "from-the-environment")
    assert G.load_key(tmp_path) == b"from-the-environment"


# ── starting ─────────────────────────────────────────────────────────────────
def _cli(root, *args):
    from keelspec.cli import main
    return main(["-C", str(root), "gateway", AGENT, *args])


def test_it_refuses_a_stale_bundle(shop, capsys):
    pol = shop / "product" / "policies" / "POL-no-refunds.md"
    pol.write_text(pol.read_text().replace("effect: deny", "effect: allow"))
    assert _cli(shop, "--any-status") == 1
    assert "PAC-079" in capsys.readouterr().err


def test_it_serves_only_deployed_agents_unless_told(shop, capsys):
    assert _cli(shop) == 1
    assert "only deployed agents are served" in capsys.readouterr().err


def test_a_drifted_server_refuses_the_start(shop):
    try:
        from mcp.server.mcpserver import MCPServer
    except ImportError:
        from mcp.server.fastmcp import FastMCP as MCPServer
    drifted = MCPServer("TOOL-catalog")

    @drifted.tool()
    def list_pets() -> list:
        return []

    def connect(tool):
        return drifted if tool["id"] == "TOOL-catalog" else shelter.SERVERS["adoptions"]
    gw = _gateway(shop, executor=MCPExecutor(connect=connect))
    try:
        with pytest.raises(ToolDrift, match="PAC-073"):
            gw.open()
    finally:
        gw.close()


def test_http_needs_a_caller_token_beyond_loopback_and_never_the_approvers():
    G.check_tokens("127.0.0.1", None, None)
    with pytest.raises(G.GatewayRefused, match="KEELSPEC_GATEWAY_TOKEN"):
        G.check_tokens("0.0.0.0", None, None)
    G.check_tokens("0.0.0.0", "caller", "approver")
    with pytest.raises(G.GatewayRefused, match="must differ"):
        G.check_tokens("127.0.0.1", "same", "same")


# ── over MCP ─────────────────────────────────────────────────────────────────
def test_the_mcp_interface_has_no_way_to_approve(gw):
    from mcp import Client

    async def go():
        async with Client(G.build_server(gw)) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            denied = await client.call_tool("TOOL-adoptions__refund_fee", {"adoption_id": "A-1"})
            return names, denied
    names, denied = asyncio.run(go())
    assert names == {t["name"] for t in gw.tools()}
    assert not any("approv" in n or "reject" in n for n in names)
    assert denied.is_error and denied.structured_content["status"] == "denied"


def test_the_front_desk_reaches_its_tools_only_through_the_gateway(gw, shop):
    """The acceptance test: an agent built without KeelSpec's runtime, whose denied
    operation and unapproved money operation never reach the tool server."""
    from mcp import Client

    async def serve(request):
        async with Client(G.build_server(gw)) as client:
            return await front_desk.handle(client, request)

    refund = asyncio.run(serve("Please refund adoption A-1"))
    assert [(s["call"], s["status"]) for s in refund] == [
        ("TOOL-catalog__list_pets", "ok"), ("TOOL-adoptions__refund_fee", "denied")]
    adopt = asyncio.run(serve("Can I adopt Biscuit? Sam Lee, sam@example.com"))
    assert [(s["call"], s["status"]) for s in adopt] == [
        ("TOOL-catalog__list_pets", "ok"), ("TOOL-catalog__get_pet", "ok"),
        ("TOOL-adoptions__record_adoption", "awaiting_approval")]
    assert "refund_fee" not in shelter.CALLS and "record_adoption" not in shelter.CALLS

    _sign(shop, 1)
    adopt = asyncio.run(serve("Can I adopt Biscuit? Sam Lee, sam@example.com"))
    assert adopt[-1]["status"] == "ok"
    assert adopt[-1]["data"]["adopter"]["email"] == "[REDACTED:pii]"
    assert shelter.CALLS.count("record_adoption") == 1 and "refund_fee" not in shelter.CALLS


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_over_http_the_caller_token_is_checked(gw):
    import uvicorn
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(G.http_app(gw, host="127.0.0.1", token="caller-t"),
                                           host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.05)
        url = f"http://127.0.0.1:{port}/mcp"
        with pytest.raises(urllib.error.HTTPError) as no_token:
            urllib.request.urlopen(urllib.request.Request(url, data=b"{}", method="POST"))
        assert no_token.value.code == 401

        async def go():
            import httpx2
            http = httpx2.AsyncClient(headers={"authorization": "Bearer caller-t"})
            async with Client(streamable_http_client(url, http_client=http)) as client:
                out = await client.call_tool("TOOL-catalog__get_pet", {"pet_id": "P-103"})
                return out.structured_content
        assert asyncio.run(go())["status"] == "ok"
    finally:
        server.should_exit = True
        thread.join(10)


def test_the_front_desk_runs_for_real_over_stdio(shop):
    """``python front_desk.py`` launches ``keelspec gateway`` as a subprocess, which
    launches the shelter's servers: the path a reader of the example takes."""
    import os
    import subprocess
    env = {**os.environ, "PYTHONPATH": str(pathlib.Path(__file__).resolve().parent.parent),
           "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run([sys.executable, "front_desk.py", "Please refund adoption A-1"],
                          cwd=shop, env=env, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert "TOOL-adoptions__refund_fee: denied" in proc.stdout
    assert "denied by POL-no-refunds" in proc.stdout
    [rec] = records.list_runs(shop)
    assert rec.outcome == "completed" and rec.steps[-1].outcome == "denied"
