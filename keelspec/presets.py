"""Named bundles of artifact types a project opts into with one config line.

    presets: [agents]

expands, before validation, into the types below. They are ordinary KeelSpec types:
the same loader, the same PAC-001..PAC-060 checks, the same LSP completion and MCP
tools. What a preset adds beyond the types is a set of library-owned checks (for
``agents``: PAC-070..PAC-077 in ``keelspec.agents``; for ``workflows``: PAC-080..PAC-089
in ``keelspec.workflows``), run only when it is enabled.

    presets: [agents, workflows]

``workflows`` builds on ``agents`` and needs it. It adds the ``workflows`` type and
lets a scenario name a ``workflow`` instead of an ``agent``.

A project that does not list a preset sees no change at all.
"""
from __future__ import annotations

from typing import Any

AGENTS: list[dict[str, Any]] = [
    {
        "name": "agents",
        "dir": "agents",
        "id_prefix": "AGENT-",
        "required": ["id", "title", "purpose", "concept", "criticality", "tools", "policies"],
        "fields": ["title", "purpose", "concept", "criticality", "tools", "policies",
                   "grounding", "scenarios", "owner", "budgets", "model_hints", "status"],
        "enums": {
            "criticality": ["low", "medium", "high"],
            "status": ["idea", "building", "simulated", "deployed", "retired"],
        },
        "references": [
            {"field": "tools", "to": "tools"},
            {"field": "policies", "to": "policies"},
            {"field": "grounding", "to": ["rules", "constraints", "terms"]},
            {"field": "scenarios", "to": "scenarios"},
        ],
    },
    {
        "name": "tools",
        "dir": "tools",
        "id_prefix": "TOOL-",
        "required": ["id", "title", "transport", "server", "operations", "data_classes"],
        "fields": ["title", "transport", "server", "operations", "data_classes",
                   "side_effects", "timeout_seconds", "max_result_bytes", "owner", "status"],
        # Written by `keelspec tools import`, read by its --check; optional so
        # existing bundles do not change.
        "optional_fields": ["imported"],
        "enums": {
            "transport": ["stdio", "http"],
            "side_effects": ["none", "read", "write", "money"],
            "status": ["idea", "building", "deployed", "retired"],
        },
    },
    {
        "name": "policies",
        "dir": "policies",
        "id_prefix": "POL-",
        "required": ["id", "title", "effect", "match"],
        "fields": ["title", "effect", "match", "when", "approvers", "rationale", "references"],
        "enums": {"effect": ["deny", "require_approval", "allow", "redact"]},
        "references": [
            {"field": "references", "to": ["rules", "constraints", "decisions"]},
        ],
    },
    {
        "name": "scenarios",
        "dir": "scenarios",
        "id_prefix": "SCN-",
        "required": ["id", "title", "agent", "input", "fixtures", "expect"],
        "fields": ["title", "agent", "input", "fixtures", "expect", "tags"],
        # Read by `keelspec eval` only; optional so existing bundles do not change.
        "optional_fields": ["judge", "eval"],
        "references": [{"field": "agent", "to": "agents"}],
    },
]

WORKFLOWS: list[dict[str, Any]] = [
    {
        "name": "workflows",
        "dir": "workflows",
        "id_prefix": "WF-",
        "required": ["id", "title", "criticality", "steps"],
        "fields": ["title", "purpose", "criticality", "owner", "status", "inputs", "start",
                   "steps", "budgets", "scenarios"],
        "enums": {
            "criticality": ["low", "medium", "high"],
            "status": ["idea", "building", "simulated", "deployed", "retired"],
        },
        "references": [{"field": "scenarios", "to": "scenarios"}],
    },
]

PRESETS: dict[str, list[dict[str, Any]]] = {"agents": AGENTS, "workflows": WORKFLOWS}
NEEDS: dict[str, list[str]] = {"workflows": ["agents"]}

# What `workflows` changes in the agents preset's scenario type: a scenario runs an
# agent or a workflow, so `agent` stops being required (keelspec.workflows checks
# that exactly one is set), and a workflow scenario can script decisions and approvals.
_WORKFLOW_SCENARIO_FIELDS = ["workflow", "decisions", "approvals"]


def _widen_scenarios(t: dict) -> dict:
    return {**t,
            "required": [f for f in t["required"] if f != "agent"],
            "fields": t["fields"] + [f for f in _WORKFLOW_SCENARIO_FIELDS if f not in t["fields"]],
            "references": t["references"] + [{"field": "workflow", "to": "workflows"}]}


def expand(data: dict) -> dict:
    """Return config data with every listed preset's types appended.

    A project type with the same name as a preset type is an error, not an override:
    the library's checks rely on the preset's shape, and a silent override would let
    them run against a schema they were not written for.
    """
    names = data.get("presets") or []
    if not names:
        return data
    unknown = [n for n in names if n not in PRESETS]
    if unknown:
        raise ValueError(f"unknown preset(s) {unknown}; known: {sorted(PRESETS)}")
    for name in names:
        missing = [n for n in NEEDS.get(name, []) if n not in names]
        if missing:
            raise ValueError(f"preset '{name}' needs {missing}: "
                             f"presets: [{', '.join(missing + list(names))}]")
    types = list(data.get("types") or [])
    declared = {t.get("name") for t in types if isinstance(t, dict)}
    for name in names:
        for t in PRESETS[name]:
            if t["name"] in declared:
                raise ValueError(
                    f"type '{t['name']}' is declared in product.config.yaml and also "
                    f"provided by preset '{name}'; remove one of them")
            t = {k: (list(v) if isinstance(v, list) else v) for k, v in t.items()}
            if t["name"] == "scenarios" and "workflows" in names:
                t = _widen_scenarios(t)
            types.append(t)
            declared.add(t["name"])
    return {**data, "types": types}
