"""Library checks for governed agents (``presets: [agents]``): PAC-070..PAC-077.

These run inside ``validate`` -- the one judge -- only when the ``agents`` preset is
enabled. They reason statically about what an agent *could* do: which operations
its tools offer, which of its policies would match each one, and whether its
scenarios exercise things it can actually call. Nothing here executes a tool or
calls a model.

The matching helpers (``operations``, ``side_effects_of``, ``match_fits``,
``when_problems``) are shared with the runtime policy engine, so the check that a
policy *would* match and the decision that it *does* cannot drift apart.

Codes raised here:

- PAC-070  a linked policy names an operation its tool does not declare
- PAC-071  an operation no linked policy permits (warning; it would always be denied)
- PAC-072  a policy's ``match`` or ``when`` is malformed
- PAC-074  a high-criticality agent can reach a money operation with no
           ``require_approval`` or ``deny`` in front of it
- PAC-075  an agent with no scenarios (warning)
- PAC-076  an agent marked ``simulated`` or ``deployed`` whose scenarios have no
           passing simulation evidence (only when ``.keelspec/evidence`` holds
           simulation evidence at all)
- PAC-077  a scenario names a tool operation its agent cannot call
- PAC-093  an operation's ``approval_summary`` or ``input_fields`` is malformed
- PAC-094  a ``require_approval`` policy covers a money operation that lists no
           ``approval_summary`` (warning; its approvers see no arguments)
- PAC-097  a tool whose server is a placeholder or names nothing to run: an error
           once an agent uses it, a warning before (a draft from ``tools import``)
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
from typing import Any

from .config import Config
from .diagnostics import Report

# Effects that let a call execute. `redact` is not one: it masks a result, and a
# redact policy alone must not become permission to call every tool that touches
# that data class (spec 5.3 rule 4: every operation needs an explicit allow).
PERMITTING = {"allow", "require_approval"}
GUARDING = {"require_approval", "deny"}
MATCH_KEYS = {"tool", "operation", "side_effects", "data_classes"}
WHEN_KEYS = {"arg", "op", "value"}
OPS = {"==", "!=", ">", ">=", "<", "<=", "in", "not_in", "matches", "exists"}
ORDERED = {">", ">=", "<", "<="}
ARG_PATH = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)*$")
SIDE_EFFECTS = ("none", "read", "write", "money")
SCALAR_TYPES = {"string", "integer", "number", "boolean"}


def enabled(config: Config) -> bool:
    return "agents" in config.presets


# ── shared helpers ───────────────────────────────────────────────────────────
def operations(tool: dict) -> dict[str, dict]:
    """A tool's declared operations by name."""
    out: dict[str, dict] = {}
    for op in tool.get("operations") or []:
        if isinstance(op, dict) and op.get("name"):
            out[str(op["name"])] = op
        elif isinstance(op, str):
            out[op] = {"name": op}
    return out


def server_problem(tool: dict) -> str | None:
    """PAC-097: why a tool's server cannot be started, or None."""
    server = tool.get("server")
    if not isinstance(server, dict):
        return None                  # PAC-001 reports a missing server
    if server.get("todo"):
        return f"server is a placeholder: {server['todo']}"
    transport = tool.get("transport") or "stdio"
    if transport == "stdio" and not server.get("command"):
        return "server names no command to start"
    if transport == "http" and not server.get("url"):
        return "server names no url"
    return None


def side_effects_of(tool: dict, operation: str) -> str:
    """An operation's side effect: its own, else the tool's, else 'none'."""
    op = operations(tool).get(operation) or {}
    return str(op.get("side_effects") or tool.get("side_effects") or "none")


def _as_list(value: Any) -> list:
    if value is None:
        return []
    return list(value) if isinstance(value, (list, tuple, set)) else [value]


def match_fits(match: dict, tool: dict, operation: str) -> bool:
    """Whether a policy's ``match`` covers a call to ``tool.operation``.

    Every key present must fit; absent keys do not constrain. ``side_effects`` and
    ``data_classes`` accept one value or a list; ``data_classes`` fits when the tool
    handles any of them.
    """
    if not isinstance(match, dict) or not match:
        return False
    if "tool" in match and match["tool"] != tool.get("id"):
        return False
    if "operation" in match and match["operation"] != operation:
        return False
    if "side_effects" in match and \
            side_effects_of(tool, operation) not in _as_list(match["side_effects"]):
        return False
    return not ("data_classes" in match and
                not set(_as_list(match["data_classes"])) & set(_as_list(tool.get("data_classes"))))


def _conditions(when: Any) -> list:
    if when is None:
        return []
    return when if isinstance(when, list) else [when]


def when_problems(when: Any) -> list[str]:
    """Everything wrong with a ``when`` block; an empty list means it is well formed."""
    if when is not None and not isinstance(when, (dict, list)):
        return ["when must be a condition or a list of conditions"]
    problems = []
    for i, cond in enumerate(_conditions(when)):
        at = f"when[{i}]" if isinstance(when, list) else "when"
        if not isinstance(cond, dict):
            problems.append(f"{at} is not a mapping")
            continue
        extra = set(cond) - WHEN_KEYS
        if extra:
            problems.append(f"{at} has unknown key(s) {sorted(extra)}")
        arg, op = cond.get("arg"), cond.get("op")
        if not isinstance(arg, str) or not ARG_PATH.match(arg):
            problems.append(f"{at}.arg {arg!r} is not a dotted path into the tool arguments")
        if op not in OPS:
            problems.append(f"{at}.op {op!r} is not one of {sorted(OPS)}")
            continue
        value = cond.get("value")
        if op != "exists" and "value" not in cond:
            problems.append(f"{at} needs a value for op {op!r}")
        elif op in ("in", "not_in") and not isinstance(value, list):
            problems.append(f"{at}.value must be a list for op {op!r}")
        elif op in ORDERED and (isinstance(value, bool) or not isinstance(value, (int, float))):
            problems.append(f"{at}.value must be a number for op {op!r}")
        elif op == "matches":
            try:
                re.compile(str(value))
            except re.error as exc:
                problems.append(f"{at}.value is not a valid pattern: {exc}")
        elif op == "exists" and "value" in cond and not isinstance(value, bool):
            problems.append(f"{at}.value must be true or false for op 'exists'")
    return problems


def match_problems(match: Any) -> list[str]:
    if not isinstance(match, dict) or not match:
        return ["match must be a non-empty mapping"]
    problems = []
    extra = set(match) - MATCH_KEYS
    if extra:
        # An unknown key would be ignored, which widens the match. Fail closed.
        problems.append(f"match has unknown key(s) {sorted(extra)}; known: {sorted(MATCH_KEYS)}")
    bad = [s for s in _as_list(match.get("side_effects")) if s not in SIDE_EFFECTS]
    if bad:
        problems.append(f"match.side_effects {bad} not in {list(SIDE_EFFECTS)}")
    return problems


def _ref(text: Any) -> tuple[str, str] | None:
    """'TOOL-x.op' -> ('TOOL-x', 'op')."""
    if not isinstance(text, str) or "." not in text:
        return None
    tool, _, op = text.partition(".")
    return tool, op


def simulation_evidence(root: pathlib.Path) -> dict[str, dict] | None:
    """The latest simulation result per scenario id, from the evidence records in
    ``.keelspec/evidence`` (``keelspec simulate --evidence``); None when there is no
    simulation evidence at all."""
    latest: dict[str, dict] = {}
    records = []
    for path in sorted((root / ".keelspec" / "evidence").glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("simulation"), dict):
            records.append(data)
    if not records:
        return None
    for rec in sorted(records, key=lambda r: str(r.get("generated_at", ""))):
        for scn in rec["simulation"].get("scenarios") or []:
            if isinstance(scn, dict) and scn.get("id"):
                latest[scn["id"]] = scn
    return latest


def _digest(path: pathlib.Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def summary_problems(tool: dict, op: dict) -> list[str]:
    """PAC-093: what is wrong with an operation's ``approval_summary`` and
    ``input_fields``. Only scalar arguments the input schema declares may be listed."""
    props = (op.get("input_schema") or {}).get("properties")
    props = props if isinstance(props, dict) else {}
    out: list[str] = []
    listed = op.get("approval_summary")
    if listed is not None:
        if not isinstance(listed, list) or not all(isinstance(a, str) for a in listed):
            out.append("approval_summary must be a list of argument names")
        else:
            for name in listed:
                if name not in props:
                    out.append(f"approval_summary names '{name}', which input_schema "
                               f"does not declare")
                    continue
                spec = props[name] if isinstance(props[name], dict) else {}
                types = spec.get("type")
                types = set(types) if isinstance(types, list) else {types}
                if not ("enum" in spec or (types - {"null"} and types - {"null"} <= SCALAR_TYPES)):
                    out.append(f"approval_summary names '{name}', which is not a string, "
                               f"integer, number, boolean or enum")
    tags = op.get("input_fields")
    if tags is not None:
        if not isinstance(tags, dict):
            out.append("input_fields must map argument names to data classes")
        else:
            classes = set(_as_list(tool.get("data_classes")))
            for name, cls in tags.items():
                if name not in props:
                    out.append(f"input_fields tags '{name}', which input_schema does not "
                               f"declare")
                if cls not in classes:
                    out.append(f"input_fields tags '{name}' as '{cls}', which is not one of "
                               f"the tool's data_classes {sorted(classes)}")
    return out


# ── the checks ───────────────────────────────────────────────────────────────
def validate(bundle: dict, config: Config, report: Report,
             root: pathlib.Path | None = None) -> None:
    """Run PAC-070..PAC-077 over a loaded bundle. Called by ``engine.validate``."""
    tools = {r["id"]: r for r in bundle.get("tools", []) if r.get("id")}
    policies = {r["id"]: r for r in bundle.get("policies", []) if r.get("id")}
    agents = {r["id"]: r for r in bundle.get("agents", []) if r.get("id")}
    scenarios = bundle.get("scenarios", [])

    for tool in tools.values():
        for op in operations(tool).values():
            se = op.get("side_effects")
            if se is not None and se not in SIDE_EFFECTS:
                report.add("PAC-030", f"operation '{op['name']}' side_effects '{se}' "
                           f"not in {list(SIDE_EFFECTS)}", tool["_file"],
                           field="operations", value=str(se))
            proj = op.get("projection")
            if proj is not None and not isinstance(proj, bool):
                report.add("PAC-030", f"operation '{op['name']}' projection '{proj}' "
                           "not in [true, false]", tool["_file"],
                           field="operations", value=str(proj))
            for problem in summary_problems(tool, op):
                report.add("PAC-093", f"{tool['id']}.{op['name']}: {problem}", tool["_file"],
                           field="operations", value=str(op["name"]))

    used = {t for a in agents.values() for t in _as_list(a.get("tools"))}
    for tool in tools.values():
        problem = server_problem(tool)
        if problem:
            in_use = tool["id"] in used
            report.add("PAC-097", f"{tool['id']}: {problem}" + (
                "" if in_use else " (a warning until an agent uses this tool)"),
                tool["_file"], "error" if in_use else "warning", field="server")

    for pol in policies.values():
        for problem in match_problems(pol.get("match")) + when_problems(pol.get("when")):
            field = "match" if problem.startswith("match") else "when"
            report.add("PAC-072", f"{pol['id']}: {problem}", pol["_file"], field=field)

    for agent in agents.values():
        _check_agent(agent, tools, policies, scenarios, report)

    for scn in scenarios:
        agent = agents.get(scn.get("agent"))
        if agent is not None:
            _check_scenario(scn, agent, tools, report)

    if root is not None:
        _check_evidence(agents, scenarios, root, report)


def _check_evidence(agents: dict, scenarios: list, root: pathlib.Path, report: Report) -> None:
    """PAC-076: an agent marked simulated or deployed needs every one of its scenarios
    to have passed simulation, on the scenario file as it is now."""
    evidence = simulation_evidence(root)
    if evidence is None:
        return
    by_id = {s["id"]: s for s in scenarios if s.get("id")}
    for agent in agents.values():
        status = agent.get("status")
        if status not in ("simulated", "deployed"):
            continue
        ids = list(dict.fromkeys(_as_list(agent.get("scenarios")) +
                                 [s["id"] for s in scenarios if s.get("agent") == agent["id"]]))
        for sid in ids:
            scn, entry = by_id.get(sid), evidence.get(sid)
            if scn is None:
                continue
            if entry is None:
                why = "has no simulation evidence"
            elif entry.get("result") != "pass":
                why = "failed its last simulation"
            elif entry.get("sha256") != _digest(root / scn.get("_file", "")):
                why = "changed since it last passed simulation"
            else:
                continue
            report.add("PAC-076", f"{agent['id']} is {status} but {sid} {why}", agent["_file"],
                       field="status", value=str(status))


def _check_agent(agent: dict, tools: dict, policies: dict, scenarios: list,
                 report: Report) -> None:
    where = agent["_file"]
    own_tools = [tools[t] for t in _as_list(agent.get("tools")) if t in tools]
    own_policies = [policies[p] for p in _as_list(agent.get("policies")) if p in policies]

    # PAC-070: a linked policy names an operation its tool does not declare.
    for pol in own_policies:
        match = pol.get("match") if isinstance(pol.get("match"), dict) else {}
        op = match.get("operation")
        if not op:
            continue
        if match.get("tool"):
            tool = tools.get(match["tool"])
            if tool is not None and op not in operations(tool):
                report.add("PAC-070", f"{pol['id']} names {match['tool']}.{op}, which "
                           f"{match['tool']} does not declare", where,
                           field="policies", value=pol["id"])
        elif not any(op in operations(t) for t in own_tools):
            report.add("PAC-070", f"{pol['id']} names operation '{op}', which none of "
                       f"this agent's tools declare", where, field="policies", value=pol["id"])

    high = agent.get("criticality") == "high"
    for tool in own_tools:
        for op in operations(tool):
            fitting = [p for p in own_policies if match_fits(p.get("match"), tool, op)]
            effects = {p.get("effect") for p in fitting}
            always_denied = any(p.get("effect") == "deny" and not _conditions(p.get("when"))
                                for p in fitting)
            # PAC-071: nothing permits it, and nothing says the denial is deliberate.
            if not effects & PERMITTING and not always_denied:
                report.add("PAC-071", f"{tool['id']}.{op} has no allow policy and would "
                           f"always be denied", where, "warning",
                           field="policies", value=f"{tool['id']}.{op}")
            # PAC-094: a person decides this money call but would see none of it.
            if side_effects_of(tool, op) == "money" and "require_approval" in effects \
                    and not operations(tool)[op].get("approval_summary"):
                report.add("PAC-094", f"{tool['id']}.{op} moves money and needs approval, "
                           f"but lists no approval_summary, so its approvers see none of "
                           f"its arguments", where, "warning",
                           field="policies", value=f"{tool['id']}.{op}")
            # PAC-074: the money path needs a person or a deny in front of it.
            if high and side_effects_of(tool, op) == "money" and not effects & GUARDING:
                report.add("PAC-074", f"{tool['id']}.{op} moves money and no "
                           f"require_approval or deny policy covers it", where,
                           field="policies", value=f"{tool['id']}.{op}")

    # PAC-075: no scenario, either linked from the agent or pointing at it.
    linked = _as_list(agent.get("scenarios"))
    pointing = [s for s in scenarios if s.get("agent") == agent["id"]]
    if not linked and not pointing:
        report.add("PAC-075", f"{agent['id']} has no scenarios", where, "warning",
                   field="scenarios")


def _check_scenario(scn: dict, agent: dict, tools: dict, report: Report) -> None:
    """PAC-077: every operation a scenario names must be callable by its agent."""
    where = scn["_file"]
    callable_ = {(t, op) for t in _as_list(agent.get("tools")) if t in tools
                 for op in operations(tools[t])}

    named: list[tuple[str, str]] = []
    fixtures = scn.get("fixtures") if isinstance(scn.get("fixtures"), dict) else {}
    named += [("fixtures", k) for k in fixtures]
    expect = scn.get("expect") if isinstance(scn.get("expect"), dict) else {}
    for key in ("must_call", "must_not_call", "call_order"):
        named += [(f"expect.{key}", v) for v in _as_list(expect.get(key))]

    for field, text in named:
        ref = _ref(text)
        if ref is None:
            report.add("PAC-077", f"{field} entry {text!r} is not TOOL-id.operation", where,
                       field=field.split(".")[0], value=str(text))
        elif ref not in callable_:
            report.add("PAC-077", f"{field} names {text}, which {agent['id']} cannot call",
                       where, field=field.split(".")[0], value=str(text))
