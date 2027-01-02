"""``keelspec tools import TOOL-x``: a draft TOOL- artifact from what already exists
(FEAT-tool-import).

Two sources:

- ``--mcp -- CMD ARGS`` (or ``--url URL``): a running MCP server's tool list. Each tool
  becomes an operation with its name, description and input schema as the server
  reports them, and ``server`` is the command or URL that was given.
- ``--openapi FILE``: a local OpenAPI 3 document. Each operation becomes one, named
  from its ``operationId``. Local ``$ref``s are resolved; nothing is fetched. There is
  no MCP server to call, so ``server`` is a placeholder (``todo``) that PAC-097 flags
  until a person points it at a real one.

The draft is deliberately unfinished, so the review that matters happens in the pull
request:

- ``side_effects: read`` only where the source says so (an MCP ``readOnlyHint``, or a
  ``GET``/``HEAD``/``OPTIONS``); everything else is ``write``. ``money`` is never
  written: only a person can decide that.
- No policies are written. With no matching policy every call is denied, so an
  imported tool can be read in the repo and reached by no agent until a reviewed
  change permits it.
- Fields whose names suggest personal data are listed in a comment for a person to
  classify under ``fields``; nothing is classified here.
- Descriptions are copied, not written: no model is called, and the same source gives
  the same file byte for byte.

The file records a digest of each operation as imported (``imported``), so
``--check`` can tell a change at the source from an edit a person made to the file.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
from typing import Any

import yaml

READ_METHODS = ("get", "head", "options")
METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
# Property names worth a person's look. Matching is a prompt to review, not a verdict.
PERSONAL_HINTS = re.compile(r"name|e-?mail|phone|address|account|card", re.IGNORECASE)
PLACEHOLDER = "point this at the MCP server that serves these operations"


class ImportError_(ValueError):
    """The source cannot be imported (bad file, unreachable server, bad id)."""


# ── shaping ──────────────────────────────────────────────────────────────────
def _clean(text: Any) -> str:
    """One line of plain text. ``---`` would end the frontmatter block, so runs of
    three or more hyphens become two."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return re.sub(r"-{3,}", "--", text)


def _digest(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(raw.encode()).hexdigest()[:16]


def _op(name: str, description: Any, schema: Any, read_only: bool) -> dict:
    schema = schema if isinstance(schema, dict) else {}
    schema = {"type": "object", "properties": {}, **schema}
    return {"name": name, "side_effects": "read" if read_only else "write",
            "description": _clean(description), "input_schema": schema,
            "_read_only": read_only}


def personal_fields(schema: dict, prefix: str = "", depth: int = 0) -> list[str]:
    """Dotted paths of string properties whose names suggest personal data."""
    out: list[str] = []
    if depth > 8 or not isinstance(schema, dict):
        return out
    for name, spec in (schema.get("properties") or {}).items():
        if not isinstance(spec, dict):
            continue
        path = f"{prefix}{name}"
        kind = spec.get("type")
        if kind == "object":
            out += personal_fields(spec, path + ".", depth + 1)
        elif kind == "array" and isinstance(spec.get("items"), dict):
            out += personal_fields(spec["items"], path + "[].", depth + 1)
        elif kind in ("string", None) and PERSONAL_HINTS.search(name):
            out.append(path)
    return out


def digests(ops: list[dict]) -> dict[str, dict]:
    return {o["name"]: {"description": _digest(o["description"]),
                        "input_schema": _digest(o["input_schema"]),
                        "read_only": o["_read_only"]} for o in ops}


# ── MCP ──────────────────────────────────────────────────────────────────────
def from_mcp(tool_id: str, transport: str, server: dict, root: str | pathlib.Path,
             timeout: float = 30.0) -> list[dict]:
    """The operations a running MCP server lists, sorted by name."""
    import anyio
    from mcp import Client

    from .fixtures import ToolError
    from .mcp_client import server_target

    tool = {"id": tool_id, "transport": transport, "server": server}

    async def listed():
        with anyio.fail_after(timeout):
            async with Client(server_target(tool, root)) as client:
                return (await client.list_tools()).tools
    try:
        tools = anyio.run(listed)
    except ToolError as exc:
        raise ImportError_(str(exc)) from exc
    except TimeoutError as exc:
        raise ImportError_(f"the server did not answer within {timeout:g}s") from exc
    except Exception as exc:
        raise ImportError_(f"cannot reach the server: {exc}") from exc
    ops = []
    for t in sorted(tools, key=lambda t: t.name):
        hints = t.annotations
        ops.append(_op(t.name, t.description, t.input_schema,
                       bool(hints and hints.read_only_hint)))
    return ops


# ── OpenAPI ──────────────────────────────────────────────────────────────────
def _resolver(doc: dict):
    def resolve(node: Any, seen: tuple[str, ...] = ()) -> Any:
        if isinstance(node, list):
            return [resolve(x, seen) for x in node]
        if not isinstance(node, dict):
            return node
        ref = node.get("$ref")
        if isinstance(ref, str):
            if not ref.startswith("#/"):
                raise ImportError_(f"$ref {ref!r} is not local; only '#/...' references "
                                   "are read, and nothing is fetched")
            if ref in seen:                  # a recursive schema: stop at one level
                return {"type": "object"}
            target: Any = doc
            for part in ref[2:].split("/"):
                part = part.replace("~1", "/").replace("~0", "~")
                if not isinstance(target, dict) or part not in target:
                    raise ImportError_(f"$ref {ref!r} does not resolve")
                target = target[part]
            return resolve(target, (*seen, ref))
        return {k: resolve(v, seen) for k, v in node.items()}
    return resolve


def _op_name(operation: dict, method: str, path: str) -> str:
    raw = operation.get("operationId") or f"{method}_{path}"
    name = re.sub(r"_+", "_", re.sub(r"[^0-9A-Za-z_]+", "_", str(raw))).strip("_")
    return name or method


def from_openapi(path: str | pathlib.Path) -> tuple[str, list[dict]]:
    """``(title, operations)`` from a local OpenAPI 3 file (YAML or JSON)."""
    path = pathlib.Path(path)
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ImportError_(f"cannot read {path}: {exc.strerror or exc}") from exc
    except yaml.YAMLError as exc:
        raise ImportError_(f"{path} is not YAML or JSON: {exc}") from exc
    if not isinstance(doc, dict) or not str(doc.get("openapi", "")).startswith("3"):
        raise ImportError_(f"{path} is not an OpenAPI 3 document (no 'openapi: 3.x')")
    resolve = _resolver(doc)
    ops: list[dict] = []
    used: set[str] = set()
    for route, item in (doc.get("paths") or {}).items():
        item = resolve(item) if isinstance(item, dict) else {}
        shared = item.get("parameters") or []
        for method in METHODS:
            operation = item.get(method)
            if not isinstance(operation, dict):
                continue
            props: dict = {}
            required: list[str] = []
            params = {(p.get("in"), p.get("name")): p for p in shared + (operation.get("parameters") or [])
                      if isinstance(p, dict) and p.get("name") and p.get("in") != "cookie"}
            for (_, pname), p in params.items():
                spec = dict(p.get("schema") or {"type": "string"})
                if p.get("description") and "description" not in spec:
                    spec["description"] = _clean(p["description"])
                props[pname] = spec
                if p.get("required") or p.get("in") == "path":
                    required.append(pname)
            body = operation.get("requestBody") or {}
            content = body.get("content") or {}
            media = content.get("application/json") or next(iter(content.values()), {})
            bschema = (media or {}).get("schema") if isinstance(media, dict) else None
            if isinstance(bschema, dict):
                bprops = bschema.get("properties")
                if bschema.get("type", "object") == "object" and isinstance(bprops, dict) \
                        and not set(bprops) & set(props):
                    props.update(bprops)
                    if body.get("required"):
                        required += [r for r in bschema.get("required") or [] if r in bprops]
                else:
                    props["body"] = bschema
                    if body.get("required"):
                        required.append("body")
            schema: dict = {"type": "object", "properties": props}
            if required:
                schema["required"] = list(dict.fromkeys(required))
            name = base = _op_name(operation, method, route)
            n = 2
            while name in used:
                name, n = f"{base}_{n}", n + 1
            used.add(name)
            description = " ".join(x for x in (_clean(operation.get("summary")),
                                               _clean(operation.get("description"))) if x)
            ops.append(_op(name, description or f"{method.upper()} {route}", schema,
                           method in READ_METHODS))
    if not ops:
        raise ImportError_(f"{path} declares no operations under 'paths'")
    title = _clean((doc.get("info") or {}).get("title"))
    return title, ops


# ── the file ─────────────────────────────────────────────────────────────────
def render(tool_id: str, *, title: str, transport: str, server: dict, source: str,
           ops: list[dict], placeholder: bool = False) -> str:
    """The draft TOOL- file. Pure: the same arguments give the same text."""
    frontmatter = {
        "id": tool_id,
        "title": title or tool_id.removeprefix("TOOL-"),
        "status": "idea",
        "transport": transport,
        "server": server,
        "data_classes": ["internal"],
        "operations": [],
        "imported": {"source": source, "operations": digests(ops)},
    }
    suspects: list[str] = []
    for o in ops:
        entry = {k: o[k] for k in ("name", "side_effects", "description", "input_schema")}
        found = personal_fields(o["input_schema"])
        if found:
            entry["fields"] = {}
            suspects.append(f"#     {o['name']}: {', '.join(found)}")
        frontmatter["operations"].append(entry)

    reads = "an MCP readOnlyHint" if transport and not placeholder else "GET, HEAD or OPTIONS"
    header = [
        f"# Drafted by `keelspec tools import` from {source}.",
        "# Review before merging:",
        f"#   - side_effects is `read` only where the source said so ({reads}); every",
        "#     other operation is `write`. Nothing is marked `money`: mark it yourself.",
        "#   - No policy permits these operations, so every call is denied until a",
        "#     reviewed change adds one.",
        "#   - data_classes is a default. Set what this tool really handles.",
    ]
    if placeholder:
        header.append("#   - server is a placeholder (PAC-097): point it at an MCP server.")
    if suspects:
        header += ["#   - Fields that may hold personal data, to tag under each operation's",
                   "#     `fields` (for example `customer.email: pii`):", *suspects]
    header.append("#   - Leave `imported` as it is: `keelspec tools import --check` reads it.")
    body = yaml.safe_dump(frontmatter, sort_keys=False, allow_unicode=True, width=88,
                          default_flow_style=False)
    prose = ("Drafted from the source named at the top of this file. The comments there "
             "list what a person must decide before any agent uses it.")
    return "---\n" + "\n".join(header) + "\n" + body + "---\n" + prose + "\n"


def check(tool: dict, ops: list[dict]) -> list[str]:
    """What changed at the source since the file was imported, one line each.

    Compares the source with the digests the import recorded, not with the file's
    operations, so a description or side effect a person edited is not a change."""
    recorded = ((tool.get("imported") or {}).get("operations")) or {}
    if not recorded:
        return [f"{tool['id']} has no `imported` record; it was not drafted by "
                "`keelspec tools import`, so there is nothing to compare"]
    now = digests(ops)
    out = [f"{tool['id']}: the source adds '{n}'" for n in sorted(set(now) - set(recorded))]
    out += [f"{tool['id']}: the source no longer has '{n}'"
            for n in sorted(set(recorded) - set(now))]
    for name in sorted(set(now) & set(recorded)):
        was, is_ = recorded[name] or {}, now[name]
        changed = [k for k in ("description", "input_schema") if was.get(k) != is_[k]]
        if bool(was.get("read_only")) != is_["read_only"]:
            changed.append("read-only" if is_["read_only"] else "now writes (no longer read-only)")
        if changed:
            out.append(f"{tool['id']}.{name}: changed at the source ({', '.join(changed)})")
    return out
