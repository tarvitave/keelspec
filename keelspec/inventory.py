"""``keelspec inventory``: the agent inventory a model-risk team asks for, derived.

One row per ``AGENT-``: what it is for, who owns it, its risk tier, what it can touch
(tools, data classes, the strongest side effect), every money operation and what
stands in front of it, who approves, which scenarios test it and whether they last
passed, and which workflows use it.

Nothing here is entered twice. Every field comes from artifacts the gate already
checks, so the inventory cannot drift from what the runtime enforces: change a
policy and the next ``keelspec inventory`` says so. It describes; it certifies
nothing.

    keelspec inventory                      # markdown table
    keelspec inventory --format csv -o build/agent-inventory.csv
    keelspec inventory --format json
"""
from __future__ import annotations

import csv
import io
import json
import pathlib
from typing import Any

from .agents import _digest, match_fits, operations, side_effects_of, simulation_evidence

ORDER = ("none", "read", "write", "money")
COLUMNS = ("id", "title", "owner", "criticality", "status", "concept", "purpose", "tools",
           "data_classes", "strongest_side_effect", "money_operations", "approvers",
           "policies", "scenarios", "simulation", "workflows", "budgets")


def _list(value: Any) -> list:
    return list(value) if isinstance(value, list) else [value] if value else []


def _guard(effects: set) -> str:
    if "deny" in effects:
        return "deny"
    if "require_approval" in effects:
        return "approval"
    if "allow" in effects:
        return "unguarded"
    return "default-deny"


def rows(bundle: dict, root: str | pathlib.Path | None = None) -> list[dict]:
    """The inventory, one dict per agent, sorted by id."""
    tools = {t["id"]: t for t in bundle.get("tools", []) if t.get("id")}
    policies = {p["id"]: p for p in bundle.get("policies", []) if p.get("id")}
    scenarios = {s["id"]: s for s in bundle.get("scenarios", []) if s.get("id")}
    evidence = simulation_evidence(pathlib.Path(root)) if root is not None else None
    out = []
    for agent in sorted(bundle.get("agents", []), key=lambda a: a.get("id") or ""):
        own_tools = [tools[t] for t in _list(agent.get("tools")) if t in tools]
        own_policies = [policies[p] for p in _list(agent.get("policies")) if p in policies]
        data_classes: list[str] = []
        strongest = "none"
        money = []
        approvers: list[str] = []
        for tool in own_tools:
            data_classes += [c for c in _list(tool.get("data_classes")) if c not in data_classes]
            for op in operations(tool):
                se = side_effects_of(tool, op)
                if se in ORDER and ORDER.index(se) > ORDER.index(strongest):
                    strongest = se
                fitting = [p for p in own_policies if match_fits(p.get("match"), tool, op)]
                if se == "money":
                    money.append({"operation": f"{tool['id']}.{op}",
                                  "guard": _guard({p.get("effect") for p in fitting})})
                for p in fitting:
                    if p.get("effect") == "require_approval":
                        approvers += [a for a in _list(p.get("approvers")) if a not in approvers]
        linked = list(dict.fromkeys(_list(agent.get("scenarios")) +
                                    [s for s, v in scenarios.items()
                                     if v.get("agent") == agent["id"]]))
        out.append({
            "id": agent["id"],
            "title": agent.get("title") or "",
            "owner": agent.get("owner") or "",
            "criticality": agent.get("criticality") or "",
            "status": agent.get("status") or "",
            "concept": agent.get("concept") or "",
            "purpose": " ".join(str(agent.get("purpose") or "").split()),
            "tools": [t["id"] for t in own_tools],
            "data_classes": data_classes,
            "strongest_side_effect": strongest,
            "money_operations": money,
            "approvers": approvers,
            "policies": [p["id"] for p in own_policies],
            "scenarios": linked,
            "simulation": _simulation(linked, scenarios, evidence, root),
            "workflows": sorted(w["id"] for w in bundle.get("workflows", [])
                                if any(isinstance(s, dict) and s.get("agent") == agent["id"]
                                       for s in w.get("steps") or [])),
            "budgets": agent.get("budgets") or {},
        })
    return out


def _simulation(ids: list[str], scenarios: dict, evidence: dict | None, root) -> str:
    """'3/3 passed', '2/3 passed', 'stale' or 'none', from .keelspec/evidence."""
    if not ids:
        return "no scenarios"
    if evidence is None:
        return "not simulated"
    passed = stale = 0
    for sid in ids:
        entry, scn = evidence.get(sid), scenarios.get(sid) or {}
        if entry is None or entry.get("result") != "pass":
            continue
        if root is not None and entry.get("sha256") != _digest(pathlib.Path(root) /
                                                                scn.get("_file", "")):
            stale += 1
        else:
            passed += 1
    note = f", {stale} changed since" if stale else ""
    return f"{passed}/{len(ids)} passed{note}"


def _cell(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(_cell(v) for v in value)
    if isinstance(value, dict):
        if "operation" in value:
            return f"{value['operation']} ({value['guard']})"
        return ", ".join(f"{k}={v}" for k, v in value.items())
    return str(value)


def render(inventory: list[dict], fmt: str = "md") -> str:
    if fmt == "json":
        return json.dumps({"schema": "keelspec-agent-inventory/1", "agents": inventory},
                          indent=2, sort_keys=True) + "\n"
    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(COLUMNS)
        for row in inventory:
            writer.writerow([_cell(row[c]) for c in COLUMNS])
        return buf.getvalue()
    lines = ["# Agent inventory", "",
             "Derived by `keelspec inventory` from the agent, tool, policy, scenario and "
             "workflow artifacts. Regenerate it; do not edit it.", ""]
    if not inventory:
        return "\n".join([*lines, "No agents.", ""])
    shown = ("id", "owner", "criticality", "status", "strongest_side_effect",
             "money_operations", "approvers", "data_classes", "simulation", "workflows")
    lines.append("| " + " | ".join(shown) + " |")
    lines.append("|" + "---|" * len(shown))
    for row in inventory:
        lines.append("| " + " | ".join(_cell(row[c]).replace("|", "\\|") or "-"
                                       for c in shown) + " |")
    for row in inventory:
        lines += ["", f"## {row['id']}: {row['title']}", "", row["purpose"] or "(no purpose)", "",
                  f"- concept: {row['concept']}",
                  f"- tools: {_cell(row['tools']) or '-'}",
                  f"- policies: {_cell(row['policies']) or '-'}",
                  f"- scenarios: {_cell(row['scenarios']) or '-'}",
                  f"- budgets: {_cell(row['budgets']) or '-'}"]
    return "\n".join(lines) + "\n"
