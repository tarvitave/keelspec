"""FEAT-tool-import: ``keelspec tools import`` drafts TOOL- files from an MCP server or
an OpenAPI file, and ``--check`` reports what changed at the source since."""
from __future__ import annotations

import json
import pathlib
import shutil
import textwrap

import pytest
import yaml

from keelspec import engine
from keelspec.cli import _split_server_command, main
from keelspec.config import load_config
from keelspec.runtime import tool_import as ti

EXAMPLE = pathlib.Path(__file__).resolve().parents[1] / "examples" / "payments-exceptions"

OPENAPI = {
    "openapi": "3.0.3",
    "info": {"title": "Card disputes"},
    "paths": {
        "/disputes/{dispute_id}": {
            "parameters": [{"name": "dispute_id", "in": "path",
                            "schema": {"type": "string"}}],
            "get": {"operationId": "getDispute", "summary": "One dispute --- by id."},
            "patch": {
                "operationId": "updateDispute",
                "requestBody": {"required": True, "content": {"application/json": {
                    "schema": {"$ref": "#/components/schemas/DisputeUpdate"}}}},
            },
        },
        "/disputes": {
            "get": {"summary": "List disputes",
                    "parameters": [{"name": "limit", "in": "query",
                                    "schema": {"type": "integer"}},
                                   {"name": "session", "in": "cookie"}]},
            "post": {"operationId": "refund.issue",
                     "description": "Refund the cardholder.",
                     "requestBody": {"content": {"application/json": {
                         "schema": {"type": "array", "items": {"type": "string"}}}}}},
        },
    },
    "components": {"schemas": {
        "DisputeUpdate": {
            "type": "object", "required": ["status"],
            "properties": {"status": {"type": "string"},
                           "cardholder": {"$ref": "#/components/schemas/Person"}}},
        "Person": {"type": "object", "properties": {
            "full_name": {"type": "string"}, "email": {"type": "string"},
            "referrer": {"$ref": "#/components/schemas/Person"}}},
    }},
}


@pytest.fixture()
def project(tmp_path):
    root = tmp_path / "ex"
    shutil.copytree(EXAMPLE, root, ignore=shutil.ignore_patterns("__pycache__"))
    (root / "api.yaml").write_text(yaml.safe_dump(OPENAPI, sort_keys=False), encoding="utf-8")
    return root


def _ks(root, *argv) -> int:
    return main(["-C", str(root), *argv])


def _frontmatter(path: pathlib.Path) -> dict:
    meta, _ = engine.parse_frontmatter(path)
    return meta


def _codes(root) -> dict[str, str]:
    report = engine.validate(load_config(root / "product.config.yaml"), root, registry=None)
    return {d.code: d.severity for d in report.diagnostics}


# ── OpenAPI ──────────────────────────────────────────────────────────────────
def test_openapi_operations_names_and_side_effects(project):
    title, ops = ti.from_openapi(project / "api.yaml")
    assert title == "Card disputes"
    by = {o["name"]: o for o in ops}
    assert list(by) == ["getDispute", "updateDispute", "get_disputes", "refund_issue"]
    assert {n: o["side_effects"] for n, o in by.items()} == {
        "getDispute": "read", "updateDispute": "write",
        "get_disputes": "read", "refund_issue": "write"}
    assert "money" not in {o["side_effects"] for o in ops}


def test_openapi_schemas_resolve_refs_and_merge_the_body(project):
    _, ops = ti.from_openapi(project / "api.yaml")
    by = {o["name"]: o for o in ops}
    upd = by["updateDispute"]["input_schema"]
    assert set(upd["properties"]) == {"dispute_id", "status", "cardholder"}
    assert upd["required"] == ["dispute_id", "status"]
    person = upd["properties"]["cardholder"]
    assert person["properties"]["referrer"] == {"type": "object"}   # recursion stops
    # cookies are not arguments; query parameters are
    assert set(by["get_disputes"]["input_schema"]["properties"]) == {"limit"}
    # a body that is not an object is one argument
    assert by["refund_issue"]["input_schema"]["properties"]["body"]["type"] == "array"


def test_openapi_descriptions_cannot_end_the_frontmatter(project):
    _, ops = ti.from_openapi(project / "api.yaml")
    assert ops[0]["description"] == "One dispute -- by id."


@pytest.mark.parametrize("doc, msg", [
    ({"swagger": "2.0"}, "not an OpenAPI 3"),
    ({"openapi": "3.1.0", "paths": {}}, "no operations"),
    ({"openapi": "3.1.0", "paths": {"/a": {"get": {"parameters": [
        {"$ref": "https://example.com/p.yaml"}]}}}}, "not local"),
    ({"openapi": "3.1.0", "paths": {"/a": {"get": {"parameters": [
        {"$ref": "#/components/nope"}]}}}}, "does not resolve"),
])
def test_openapi_refuses_what_it_cannot_read(tmp_path, doc, msg):
    path = tmp_path / "api.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(ti.ImportError_, match=msg):
        ti.from_openapi(path)


# ── the file ─────────────────────────────────────────────────────────────────
def test_import_openapi_writes_a_draft_that_exposes_nothing(project, capsys):
    assert _ks(project, "tools", "import", "TOOL-disputes", "--openapi", "api.yaml") == 0
    path = project / "product" / "tools" / "TOOL-disputes.md"
    text = path.read_text(encoding="utf-8")
    meta = _frontmatter(path)
    assert meta["server"] == {"todo": ti.PLACEHOLDER}
    assert meta["status"] == "idea" and meta["data_classes"] == ["internal"]
    # personal-data candidates are listed for a person, not classified
    assert "#     updateDispute: cardholder.full_name, cardholder.email" in text
    upd = next(o for o in meta["operations"] if o["name"] == "updateDispute")
    assert upd["fields"] == {}
    assert "Nothing is marked `money`" in text
    # no policy was written
    assert not any("disputes" in p.name.lower()
                   for p in (project / "product" / "policies").iterdir())
    # no agent uses it yet, so the placeholder is a warning, not an error
    assert _ks(project, "build") == 0
    assert _codes(project).get("PAC-097") == "warning"


def test_the_placeholder_blocks_once_an_agent_uses_the_tool(project):
    assert _ks(project, "tools", "import", "TOOL-disputes", "--openapi", "api.yaml") == 0
    agent = next((project / "product" / "agents").glob("AGENT-*.md"))
    text = agent.read_text(encoding="utf-8")
    old = "tools: [TOOL-payments-ledger, TOOL-iso20022-parser, TOOL-case-management]"
    assert old in text
    agent.write_text(text.replace(old, old[:-1] + ", TOOL-disputes]"), encoding="utf-8")
    assert _ks(project, "build") == 0
    codes = _codes(project)
    assert codes.get("PAC-097") == "error"
    assert codes.get("PAC-071") == "warning"      # and every operation is denied


def test_the_same_source_gives_the_same_bytes(project):
    _, ops = ti.from_openapi(project / "api.yaml")
    kwargs = {"title": "Disputes", "transport": "stdio", "server": {"todo": ti.PLACEHOLDER},
              "source": "x", "ops": ops, "placeholder": True}
    assert ti.render("TOOL-a", **kwargs) == ti.render("TOOL-a", **kwargs)


def test_import_never_overwrites(project, capsys):
    target = project / "product" / "tools" / "TOOL-case-management.md"
    before = target.read_bytes()
    assert _ks(project, "tools", "import", "TOOL-case-management",
               "--openapi", "api.yaml") == 1
    assert target.read_bytes() == before
    assert "never overwrites" in capsys.readouterr().err


@pytest.mark.parametrize("argv", [
    ["tools", "import", "TOOL-x"],                                   # no source
    ["tools", "import", "disputes", "--openapi", "api.yaml"],        # not a TOOL- id
    ["tools", "import", "TOOL-x", "--openapi", "api.yaml", "--url", "http://h/mcp"],
    ["tools", "import", "TOOL-x", "--mcp"],                          # no command
])
def test_import_usage_errors(project, argv):
    assert _ks(project, *argv) == 2


def test_server_command_is_split_off_only_for_tools_import():
    assert _split_server_command(["tools", "import", "TOOL-x", "--mcp", "--", "python",
                                  "-m", "srv", "--port", "1"]) == (
        ["tools", "import", "TOOL-x", "--mcp"], ["python", "-m", "srv", "--port", "1"])
    assert _split_server_command(["validate", "--", "x"]) == (["validate", "--", "x"], [])


# ── --check ──────────────────────────────────────────────────────────────────
def _tool(meta: dict) -> dict:
    return {"id": meta["id"], "imported": meta.get("imported")}


def test_check_reports_source_changes_not_a_persons_edits(project):
    _, ops = ti.from_openapi(project / "api.yaml")
    text = ti.render("TOOL-d", title="d", transport="stdio", server={"todo": "x"},
                     source="s", ops=ops, placeholder=True)
    path = project / "TOOL-d.md"
    # a person marks a refund as money and rewrites its description
    path.write_text(text.replace("side_effects: write\n  description: Refund the cardholder.",
                                 "side_effects: money\n  description: Refunds money."),
                    encoding="utf-8")
    tool = _tool(_frontmatter(path))
    assert ti.check(tool, ops) == []

    changed = [dict(o) for o in ops if o["name"] != "get_disputes"]
    changed[0] = {**changed[0], "description": "Something else", "_read_only": False}
    changed.append(ti._op("closeDispute", "", {}, False))
    assert ti.check(tool, changed) == [
        "TOOL-d: the source adds 'closeDispute'",
        "TOOL-d: the source no longer has 'get_disputes'",
        "TOOL-d.getDispute: changed at the source (description, now writes "
        "(no longer read-only))",
    ]


def test_check_needs_an_imported_record():
    assert "was not drafted" in ti.check({"id": "TOOL-x"}, [])[0]


def test_check_cli_exit_codes(project, capsys):
    assert _ks(project, "tools", "import", "TOOL-disputes", "--openapi", "api.yaml") == 0
    assert _ks(project, "build") == 0
    assert _ks(project, "tools", "import", "TOOL-disputes", "--check",
               "--openapi", "api.yaml") == 0
    doc = dict(OPENAPI, paths={**OPENAPI["paths"], "/extra": {"delete": {
        "operationId": "purge"}}})
    (project / "api.yaml").write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    capsys.readouterr()
    assert _ks(project, "tools", "import", "TOOL-disputes", "--check",
               "--openapi", "api.yaml") == 1
    assert "the source adds 'purge'" in capsys.readouterr().out
    assert _ks(project, "tools", "import", "TOOL-nope", "--check",
               "--openapi", "api.yaml") == 2


def test_personal_fields_walks_objects_and_arrays():
    schema = {"properties": {
        "card_last4": {"type": "string"}, "amount": {"type": "integer"},
        "payer": {"type": "object", "properties": {"phone": {"type": "string"}}},
        "items": {"type": "array", "items": {"type": "object", "properties": {
            "account_id": {"type": "string"}}}}}}
    assert ti.personal_fields(schema) == ["card_last4", "payer.phone", "items[].account_id"]


# ── MCP ──────────────────────────────────────────────────────────────────────
READ_ONLY_SERVER = textwrap.dedent('''
    from mcp.server.mcpserver import MCPServer
    from mcp.types import ToolAnnotations

    server = MCPServer("probe")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    def lookup(customer_email: str) -> str:
        """Find a customer."""
        return customer_email

    @server.tool()
    def close(case_id: str) -> str:
        """Close a case."""
        return case_id

    server.run()
''')


def test_import_mcp_reads_the_servers_list_and_read_only_hints(project, capfd):
    pytest.importorskip("mcp")
    (project / "probe_server.py").write_text(READ_ONLY_SERVER, encoding="utf-8")
    assert _ks(project, "tools", "import", "TOOL-probe", "--mcp", "--",
               "python", "probe_server.py") == 0
    meta = _frontmatter(project / "product" / "tools" / "TOOL-probe.md")
    assert meta["server"] == {"command": "python", "args": ["probe_server.py"]}
    assert [(o["name"], o["side_effects"], o["description"]) for o in meta["operations"]] == [
        ("close", "write", "Close a case."), ("lookup", "read", "Find a customer.")]
    assert meta["imported"]["operations"]["lookup"]["read_only"] is True
    assert _ks(project, "build") == 0
    assert "PAC-097" not in _codes(project)
    assert _ks(project, "tools", "import", "TOOL-probe", "--check", "--mcp", "--",
               "python", "probe_server.py") == 0


def test_import_mcp_reports_an_unreachable_server(project, capfd):
    pytest.importorskip("mcp")
    assert _ks(project, "tools", "import", "TOOL-probe", "--mcp", "--",
               "python", "-c", "import sys; sys.exit(3)") == 1
    err = capfd.readouterr().err
    assert "cannot import TOOL-probe" in err and "fileno" not in err
    assert not (project / "product" / "tools" / "TOOL-probe.md").exists()
