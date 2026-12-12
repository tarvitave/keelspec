"""Library checks for governed workflows (``presets: [agents, workflows]``): PAC-080..089.

A ``WF-`` artifact declares a graph of steps. **The workflow decides the path; agents
only decide inside a step.** No planner agent picks the next step: where a model has
to choose, it is a ``decision`` step with a closed set of choices declared here, and
each choice routes to a step named here. Every path a run can take is therefore in
the file, which is what lets ``validate`` -- the one judge -- reason about all of
them before anything runs.

Step kinds, and who decides at each:

=========  ===================================================  ====================
kind       what it does                                         who decides
=========  ===================================================  ====================
agent      one governed run of an AGENT-, its own tools and      the model, inside
           policies                                              the step
decision   the model picks one of ``choices`` (and may fill      the model, from a
           declared ``outputs``); no tools are offered           closed set
rule       a deterministic branch on data: ``rule`` is a         code
           ``when``-style condition; ``then`` / ``else``
tool       one direct call to ``tool.operation``, no model       the spec
human      approval by a person: ``approved`` / ``rejected`` /   a person
           ``timeout.next``
handoff    hand the case to a team or system and stop            the spec
end        stop: the workflow completed                          the spec
=========  ===================================================  ====================

Steps read data with references: ``{input.case_id}`` (the workflow's declared
``inputs``) or ``{lookup.amount_minor}`` (an earlier step's output), in a tool step's
``args`` and an agent or decision step's ``input``; a rule's ``arg`` is the same path
without braces. ``parallel``, ``join`` and ``subworkflow`` are not step kinds yet.

Codes raised here:

- PAC-080  a step cannot be reached from ``start``
- PAC-081  a cycle where no step sets ``max_visits``
- PAC-082  a route to a step that does not exist, or a choice with no route
- PAC-083  a step that moves money is reachable without passing the ``approved``
           branch of a human step (PAC-074's rule, extended to every path)
- PAC-084  a human step with no timeout, or no step to escalate to
- PAC-085  a step reads an output no step before it on every path produces
- PAC-086  the budget is smaller than the cheapest complete path needs (warning)
- PAC-087  a branch no scenario's ``expect.path`` takes (warning)
- PAC-088  a malformed step: duplicate id, unknown kind, a field its kind needs
- PAC-089  a workflow scenario that does not fit its workflow

Unresolved agent, tool and operation names in a step are PAC-020, as anywhere else.
"""
from __future__ import annotations

import heapq
import pathlib
import re
from collections import deque
from typing import Any

from .agents import GUARDING, match_fits, operations, side_effects_of, when_problems
from .config import Config
from .diagnostics import Report

KINDS = ("agent", "decision", "rule", "tool", "human", "handoff", "end")
NOT_YET = ("parallel", "join", "subworkflow")
TERMINAL = {"handoff", "end"}
BRANCHING = {"decision", "rule", "human"}
NEEDS = {
    "agent": ("agent", "next"),
    "decision": ("agent", "choices"),
    "rule": ("rule", "then", "else"),
    "tool": ("tool", "operation", "next"),
    "human": ("approvers", "approved"),
    "handoff": ("to",),
    "end": (),
}
HUMAN_OUTCOMES = ("approved", "rejected", "timeout")
REF = re.compile(r"\{([A-Za-z_][A-Za-z0-9_-]*)\.([A-Za-z0-9_][A-Za-z0-9_.]*)\}")
RESERVED = {"input"}


def enabled(config: Config) -> bool:
    return "workflows" in config.presets


# ── the graph (shared with the simulator) ────────────────────────────────────
def steps_of(wf: dict) -> list[dict]:
    raw = wf.get("steps")
    return [s for s in raw if isinstance(s, dict)] if isinstance(raw, list) else []


def step_map(wf: dict) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for s in steps_of(wf):
        if isinstance(s.get("id"), str) and s["id"] and s["id"] not in out:
            out[s["id"]] = s
    return out


def start_of(wf: dict) -> str | None:
    if wf.get("start"):
        return str(wf["start"])
    first = next(iter(step_map(wf)), None)
    return first


def edges(step: dict) -> list[tuple[str | None, Any]]:
    """A step's outgoing routes as (branch label, target). Unlabelled for a plain
    ``next``; ``choice`` / ``then`` / ``else`` / ``approved`` ... for a branch."""
    kind = step.get("kind")
    if kind in ("agent", "tool"):
        return [(None, step.get("next"))] if step.get("next") is not None else []
    if kind == "decision":
        choices = step.get("choices")
        return [(str(c), t) for c, t in choices.items()] if isinstance(choices, dict) else []
    if kind == "rule":
        return [(b, step.get(b)) for b in ("then", "else") if step.get(b) is not None]
    if kind == "human":
        out = [(o, step.get(o)) for o in ("approved", "rejected") if step.get(o) is not None]
        timeout = step.get("timeout")
        if isinstance(timeout, dict) and timeout.get("next") is not None:
            out.append(("timeout", timeout["next"]))
        return out
    return []


def label(step_id: str, branch: str | None) -> str:
    """How a step appears in a path: ``classify:repair``, or ``investigate``."""
    return f"{step_id}:{branch}" if branch else step_id


def _graph(steps: dict[str, dict]) -> dict[str, list[tuple[str | None, str]]]:
    """Only the routes whose target exists (PAC-082 reports the rest)."""
    return {sid: [(b, t) for b, t in edges(s) if isinstance(t, str) and t in steps]
            for sid, s in steps.items()}


def reachable(graph: dict, start: str, skip=lambda sid, branch: False) -> dict[str, str | None]:
    """Breadth-first from ``start``: each reached step and the step it was reached
    from. ``skip(sid, branch)`` excludes a route."""
    parent: dict[str, str | None] = {start: None}
    queue = deque([start])
    while queue:
        sid = queue.popleft()
        for branch, target in graph.get(sid, []):
            if target not in parent and not skip(sid, branch):
                parent[target] = sid
                queue.append(target)
    return parent


def _route(parent: dict[str, str | None], sid: str) -> list[str]:
    out = [sid]
    while parent.get(out[-1]) is not None:
        out.append(parent[out[-1]])  # type: ignore[arg-type]
    return out[::-1]


def outputs_of(step: dict) -> set[str] | None:
    """What a step makes available to later steps; None means "whatever it returns"."""
    kind = step.get("kind")
    declared = [str(o) for o in step.get("outputs") or []] if isinstance(
        step.get("outputs"), list) else []
    if kind == "agent":
        return {"answer", "outcome"}
    if kind == "decision":
        return {"choice", *declared}
    if kind == "human":
        return {"decision", "by"}
    if kind == "rule":
        return {"result"}
    if kind == "tool":
        return set(declared) if isinstance(step.get("outputs"), list) else None
    return set()


def reads(step: dict) -> list[tuple[str, str]]:
    """Every (source, dotted field) a step reads."""
    found: list[tuple[str, str]] = []

    def scan(value: Any) -> None:
        if isinstance(value, str):
            found.extend(REF.findall(value))
        elif isinstance(value, dict):
            for v in value.values():
                scan(v)
        elif isinstance(value, list):
            for v in value:
                scan(v)

    scan(step.get("args"))
    scan(step.get("input"))
    rule = step.get("rule")
    for cond in rule if isinstance(rule, list) else [rule] if isinstance(rule, dict) else []:
        arg = cond.get("arg") if isinstance(cond, dict) else None
        if isinstance(arg, str) and "." in arg:
            src, _, rest = arg.partition(".")
            found.append((src, rest))
    return found


def unguarded_money(agent: dict, tools: dict, policies: dict) -> list[str]:
    """The money operations an agent may run with no person in front of them: an
    ``allow`` fits and no ``require_approval`` or ``deny`` does."""
    own_policies = [policies[p] for p in agent.get("policies") or [] if p in policies]
    out = []
    for tid in agent.get("tools") or []:
        tool = tools.get(tid)
        if tool is None:
            continue
        for op in operations(tool):
            if side_effects_of(tool, op) != "money":
                continue
            effects = {p.get("effect") for p in own_policies if match_fits(p.get("match"), tool, op)}
            if "allow" in effects and not effects & GUARDING:
                out.append(f"{tid}.{op}")
    return out


def moves_money(step: dict, tools: dict, agents: dict, policies: dict) -> str | None:
    """Why a step moves money, or None. A decision step is offered no tools."""
    if step.get("kind") == "tool":
        tool = tools.get(step.get("tool"))
        if tool is not None and side_effects_of(tool, str(step.get("operation"))) == "money":
            return f"calls {tool['id']}.{step.get('operation')}"
    if step.get("kind") == "agent":
        agent = agents.get(step.get("agent"))
        if agent is not None:
            ops = unguarded_money(agent, tools, policies)
            if ops:
                return f"runs {agent['id']}, which may call {', '.join(ops)} unattended"
    return None


def callable_ops(wf: dict, tools: dict, agents: dict) -> set[str]:
    """Every TOOL-x.op a run of this workflow can execute."""
    out: set[str] = set()
    for s in steps_of(wf):
        if s.get("kind") == "tool" and s.get("tool") in tools:
            out.add(f"{s['tool']}.{s.get('operation')}")
        if s.get("kind") == "agent" and s.get("agent") in agents:
            for tid in agents[s["agent"]].get("tools") or []:
                if tid in tools:
                    out |= {f"{tid}.{op}" for op in operations(tools[tid])}
    return out


# ── the checks ───────────────────────────────────────────────────────────────
def validate(bundle: dict, config: Config, report: Report,
             root: pathlib.Path | None = None) -> None:
    """Run PAC-080..PAC-089 over a loaded bundle. Called by ``engine.validate``."""
    tools = {r["id"]: r for r in bundle.get("tools", []) if r.get("id")}
    agents = {r["id"]: r for r in bundle.get("agents", []) if r.get("id")}
    policies = {r["id"]: r for r in bundle.get("policies", []) if r.get("id")}
    workflows = {r["id"]: r for r in bundle.get("workflows", []) if r.get("id")}
    scenarios = bundle.get("scenarios", [])

    for wf in workflows.values():
        _check_workflow(wf, tools, agents, policies, report)

    for scn in scenarios:
        where = scn["_file"]
        if not scn.get("agent") and not scn.get("workflow"):
            report.add("PAC-001", "missing required field 'agent' or 'workflow'", where,
                       field="agent")
        elif scn.get("agent") and scn.get("workflow"):
            report.add("PAC-089", "names both an agent and a workflow; a scenario runs one",
                       where, field="workflow", value=str(scn["workflow"]))
        elif scn.get("workflow") in workflows:
            _check_scenario(scn, workflows[scn["workflow"]], tools, agents, report)

    for wf in workflows.values():
        for sid in wf.get("scenarios") or []:
            scn = next((s for s in scenarios if s.get("id") == sid), None)
            if scn is not None and scn.get("workflow") != wf["id"]:
                report.add("PAC-089", f"{sid} is listed in scenarios but does not name "
                           f"workflow: {wf['id']}", wf["_file"], field="scenarios", value=sid)
        _check_coverage(wf, scenarios, report)


def _check_workflow(wf: dict, tools: dict, agents: dict, policies: dict,
                    report: Report) -> None:
    where = wf["_file"]

    def add(code: str, message: str, value: str = "", severity: str = "error") -> None:
        report.add(code, f"{wf['id']}: {message}", where, severity, field="steps", value=value)

    raw = wf.get("steps")
    if not isinstance(raw, list):
        add("PAC-088", "steps must be a list of steps")
        return
    steps: dict[str, dict] = {}
    for i, s in enumerate(raw):
        if not isinstance(s, dict) or not isinstance(s.get("id"), str) or not s.get("id"):
            add("PAC-088", f"steps[{i}] has no id")
            continue
        sid = s["id"]
        if sid in steps:
            add("PAC-088", f"step id '{sid}' is used twice", sid)
            continue
        if sid in RESERVED:
            add("PAC-088", f"step id '{sid}' is reserved for the workflow's inputs", sid)
            continue
        steps[sid] = s
        _check_step(s, add, tools, agents)

    start = start_of(wf)
    if start is None:
        add("PAC-088", "has no steps")
        return
    if start not in steps:
        add("PAC-082", f"start '{start}' is not a step", start)
        return
    for sid, s in steps.items():
        for branch, target in edges(s):
            if target is None or (isinstance(target, str) and target not in steps):
                where_to = f"choice '{branch}'" if s.get("kind") == "decision" else \
                    (branch or "next")
                what = "routes nowhere" if target is None else f"routes to '{target}', which is not a step"
                add("PAC-082", f"step '{sid}' {where_to} {what}", sid)

    graph = _graph(steps)
    parent = reachable(graph, start)
    for sid in steps:
        if sid not in parent:
            add("PAC-080", f"step '{sid}' cannot be reached from '{start}'", sid)

    _check_cycles(steps, graph, add)
    _check_money(steps, graph, start, tools, agents, policies, add)
    for sid, s in steps.items():
        if s.get("kind") == "human":
            _check_timeout(sid, s, steps, add)
    _check_reads(wf, steps, graph, start, parent, add)
    _check_budget(wf, steps, graph, start, agents, add)


def _check_step(s: dict, add, tools: dict, agents: dict) -> None:
    sid, kind = s["id"], s.get("kind")
    if kind not in KINDS:
        later = " (not a step kind yet)" if kind in NOT_YET else ""
        add("PAC-088", f"step '{sid}' kind {kind!r} is not one of {list(KINDS)}{later}", sid)
        return
    for need in NEEDS[kind]:
        if s.get(need) in (None, "", [], {}):
            add("PAC-088", f"step '{sid}' ({kind}) needs '{need}'", sid)
    if s.get("agent") and kind in ("agent", "decision") and s["agent"] not in agents:
        report_ref = f"step '{sid}' agent '{s['agent']}' does not resolve to an agents id"
        add("PAC-020", report_ref, str(s["agent"]))
    if kind == "tool" and s.get("tool"):
        tool = tools.get(s["tool"])
        if tool is None:
            add("PAC-020", f"step '{sid}' tool '{s['tool']}' does not resolve to a tools id",
                str(s["tool"]))
        elif s.get("operation") and s["operation"] not in operations(tool):
            add("PAC-020", f"step '{sid}' operation '{s['operation']}' is not declared on "
                f"{tool['id']}", f"{tool['id']}.{s['operation']}")
    if kind == "decision" and s.get("choices") is not None and not isinstance(s["choices"], dict):
        add("PAC-088", f"step '{sid}' choices must map each choice to the step it routes to", sid)
    if kind == "rule" and s.get("rule") is not None:
        for problem in when_problems(s["rule"]):
            add("PAC-088", f"step '{sid}' rule: {problem.replace('when', 'rule', 1)}", sid)
    if kind == "human" and s.get("approvers") is not None and not isinstance(s["approvers"], list):
        add("PAC-088", f"step '{sid}' approvers must be a list of roles", sid)
    if "max_visits" in s and (isinstance(s["max_visits"], bool) or
                              not isinstance(s["max_visits"], int) or s["max_visits"] < 1):
        add("PAC-088", f"step '{sid}' max_visits must be a whole number of at least 1", sid)
    if "outputs" in s and not isinstance(s["outputs"], list):
        add("PAC-088", f"step '{sid}' outputs must be a list of field names", sid)


def _check_cycles(steps: dict, graph: dict, add) -> None:
    """PAC-081: every strongly connected group of steps (a loop) needs a bound."""
    reach = {sid: set(reachable(graph, sid)) for sid in steps}
    seen: set[str] = set()
    for sid in steps:
        if sid in seen:
            continue
        group = [o for o in steps if o in reach[sid] and sid in reach[o]]
        seen.update(group)
        loops = len(group) > 1 or any(t == sid for _, t in graph[sid])
        if loops and not any(isinstance(steps[g].get("max_visits"), int) for g in group):
            add("PAC-081", f"steps {', '.join(group)} form a loop with no bound; "
                f"set max_visits on one of them", sid)


def _check_money(steps: dict, graph: dict, start: str, tools: dict, agents: dict,
                 policies: dict, add) -> None:
    """PAC-083: walk every route from start that does not pass an approval."""
    def through_approval(sid: str, branch: str | None) -> bool:
        return steps[sid].get("kind") == "human" and branch == "approved"
    parent = reachable(graph, start, skip=through_approval)
    for sid in steps:
        if sid not in parent:
            continue
        why = moves_money(steps[sid], tools, agents, policies)
        if why:
            add("PAC-083", f"step '{sid}' {why}, and is reachable with no approval: "
                f"{' -> '.join(_route(parent, sid))}", sid)


def _check_timeout(sid: str, s: dict, steps: dict, add) -> None:
    timeout = s.get("timeout")
    if not isinstance(timeout, dict):
        add("PAC-084", f"human step '{sid}' has no timeout; a request nobody answers "
            f"would hold the case forever", sid)
        return
    duration = [timeout.get(k) for k in ("minutes", "hours", "days")
                if isinstance(timeout.get(k), (int, float)) and not isinstance(timeout.get(k), bool)
                and timeout.get(k) > 0]
    if not duration:
        add("PAC-084", f"human step '{sid}' timeout needs minutes, hours or days", sid)
    if not timeout.get("next"):
        add("PAC-084", f"human step '{sid}' timeout names no step to escalate to (next)", sid)


def _dominators(graph: dict, start: str, nodes: list[str]) -> dict[str, set[str]]:
    preds: dict[str, list[str]] = {n: [] for n in nodes}
    for sid in nodes:
        for _, t in graph[sid]:
            if t in preds:
                preds[t].append(sid)
    every = set(nodes)
    dom = {n: set(every) for n in nodes}
    dom[start] = {start}
    changed = True
    while changed:
        changed = False
        for n in nodes:
            if n == start:
                continue
            ps = [dom[p] for p in preds[n]]
            new = {n} | (set.intersection(*ps) if ps else set())
            if new != dom[n]:
                dom[n], changed = new, True
    return dom


def _check_reads(wf: dict, steps: dict, graph: dict, start: str, parent: dict, add) -> None:
    """PAC-085: a step may read the inputs, and the outputs of steps that run before
    it on every path to it."""
    inputs = wf.get("inputs")
    declared = {str(i) for i in inputs} if isinstance(inputs, list) else None
    nodes = [s for s in steps if s in parent]
    dom = _dominators(graph, start, nodes)
    for sid in nodes:
        for src, field in reads(steps[sid]):
            head = field.split(".", 1)[0]
            ref = f"{src}.{field}"
            if src == "input":
                if declared is None:
                    add("PAC-085", f"step '{sid}' reads {ref}, but the workflow declares no "
                        f"inputs", sid)
                elif head not in declared:
                    add("PAC-085", f"step '{sid}' reads {ref}, which is not one of the "
                        f"inputs {sorted(declared)}", sid)
                continue
            if src not in steps:
                add("PAC-085", f"step '{sid}' reads {ref}, but '{src}' is not a step", sid)
                continue
            if src == sid or src not in dom.get(sid, set()):
                add("PAC-085", f"step '{sid}' reads {ref}, but '{src}' does not run before "
                    f"it on every path", sid)
                continue
            produced = outputs_of(steps[src])
            if produced is not None and head not in produced:
                add("PAC-085", f"step '{sid}' reads {ref}, but '{src}' produces "
                    f"{sorted(produced) or 'nothing'}", sid)


def _check_budget(wf: dict, steps: dict, graph: dict, start: str, agents: dict, add) -> None:
    """PAC-086 (warning): on the cheapest route to an end, the agent steps' own
    budgets add up to more than the workflow allows. Agent budgets are ceilings, so
    this says the workflow may run out, not that it will."""
    budgets = wf.get("budgets") if isinstance(wf.get("budgets"), dict) else {}

    def number(v: Any) -> float | None:
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    def weight(sid: str, key: str) -> float:
        s = steps[sid]
        agent = agents.get(s.get("agent")) if s.get("kind") == "agent" else None
        own = number(((agent or {}).get("budgets") or {}).get(key)) if agent else None
        if key == "max_steps":
            return own if own is not None else 1.0
        return own or 0.0

    def ends(sid: str) -> bool:
        s = steps[sid]
        return s.get("kind") in TERMINAL or (s.get("kind") == "human" and not s.get("rejected"))

    for key, unit in (("max_cost_usd", "USD"), ("max_steps", "steps")):
        limit = number(budgets.get(key))
        if limit is None:
            continue
        best: dict[str, float] = {start: weight(start, key)}
        heap = [(best[start], start)]
        cheapest = None
        while heap:
            cost, sid = heapq.heappop(heap)
            if cost > best.get(sid, float("inf")):
                continue
            if ends(sid):
                cheapest = cost
                break
            for _, t in graph[sid]:
                c = cost + weight(t, key)
                if c < best.get(t, float("inf")):
                    best[t] = c
                    heapq.heappush(heap, (c, t))
        if cheapest is not None and cheapest > limit:
            add("PAC-086", f"budgets.{key} is {limit:g} {unit}, but the cheapest route to an "
                f"end needs up to {cheapest:g} by its agents' own budgets", key, "warning")


def branches(wf: dict) -> list[str]:
    """Every branch a run can take, as it appears in a path: ``classify:repair``."""
    steps = step_map(wf)
    start = start_of(wf)
    if start not in steps:
        return []
    graph = _graph(steps)
    parent = reachable(graph, start)
    return [label(sid, b) for sid in steps if sid in parent and steps[sid].get("kind") in BRANCHING
            for b, _ in graph[sid]]


def _check_coverage(wf: dict, scenarios: list, report: Report) -> None:
    """PAC-087 (warning): every branch is taken by some scenario's expected path."""
    mine = [s for s in scenarios if s.get("workflow") == wf["id"]]
    taken: set[str] = set()
    for scn in mine:
        expect = scn.get("expect") if isinstance(scn.get("expect"), dict) else {}
        taken |= {str(p) for p in expect.get("path") or [] if isinstance(p, str)}
    all_branches = branches(wf)
    if not mine and not all_branches:
        report.add("PAC-087", f"{wf['id']}: has no scenarios", wf["_file"], "warning",
                   field="scenarios")
    for b in all_branches:
        if b not in taken:
            report.add("PAC-087", f"{wf['id']}: no scenario's expect.path takes {b}",
                       wf["_file"], "warning", field="scenarios", value=b)


def _check_scenario(scn: dict, wf: dict, tools: dict, agents: dict, report: Report) -> None:
    """PAC-089: a workflow scenario's path, scripted decisions and approvals, input and
    fixtures must all fit the workflow it names."""
    where = scn["_file"]

    def add(message: str, field: str, value: str = "") -> None:
        report.add("PAC-089", f"{scn['id']}: {message}", where, field=field, value=value)

    steps = step_map(wf)
    graph = _graph(steps)
    inputs = wf.get("inputs")
    if isinstance(inputs, list) and inputs:
        given = scn.get("input") if isinstance(scn.get("input"), dict) else None
        if given is None:
            add(f"input must be a mapping with {wf['id']}'s inputs {list(inputs)}", "input")
        else:
            for name in inputs:
                if name not in given:
                    add(f"input has no '{name}', which {wf['id']} declares", "input", str(name))

    decisions = scn.get("decisions") if isinstance(scn.get("decisions"), dict) else {}
    for sid, made in decisions.items():
        step = steps.get(sid)
        if step is None or step.get("kind") != "decision":
            add(f"decisions names '{sid}', which is not a decision step", "decisions", str(sid))
            continue
        choice = made.get("choice") if isinstance(made, dict) else made
        if not isinstance(step.get("choices"), dict) or choice not in step["choices"]:
            add(f"decisions.{sid} is {choice!r}, not one of "
                f"{list(step.get('choices') or {})}", "decisions", str(sid))
    approvals = scn.get("approvals") if isinstance(scn.get("approvals"), dict) else {}
    for sid, outcome in approvals.items():
        step = steps.get(sid)
        if step is None or step.get("kind") != "human":
            add(f"approvals names '{sid}', which is not a human step", "approvals", str(sid))
        elif outcome not in HUMAN_OUTCOMES:
            add(f"approvals.{sid} is {outcome!r}, not one of {list(HUMAN_OUTCOMES)}",
                "approvals", str(sid))

    reachable_ops = callable_ops(wf, tools, agents)
    fixtures = scn.get("fixtures") if isinstance(scn.get("fixtures"), dict) else {}
    expect = scn.get("expect") if isinstance(scn.get("expect"), dict) else {}
    named = [("fixtures", k) for k in fixtures]
    for key in ("must_call", "must_not_call"):
        values = expect.get(key)
        named += [(f"expect.{key}", v) for v in
                  (values if isinstance(values, list) else [values] if values else [])]
    for field, text in named:
        if str(text) not in reachable_ops:
            add(f"{field} names {text}, which no step of {wf['id']} can call",
                field.split(".")[0], str(text))

    path = expect.get("path")
    if path is None:
        return
    if not isinstance(path, list) or not path:
        add("expect.path must be a list of steps", "expect")
        return
    previous: str | None = None
    for i, entry in enumerate(path):
        sid, _, branch = str(entry).partition(":")
        step = steps.get(sid)
        if step is None:
            add(f"expect.path[{i}] '{entry}' is not a step of {wf['id']}", "expect", str(entry))
            return
        labels = [b for b, _ in edges(step)]
        if step.get("kind") in BRANCHING and branch not in labels:
            add(f"expect.path[{i}] '{entry}' needs one of "
                f"{[label(sid, b) for b in labels]}", "expect", str(entry))
            return
        if step.get("kind") not in BRANCHING and branch:
            add(f"expect.path[{i}] '{entry}': {sid} does not branch", "expect", str(entry))
            return
        if previous is None:
            if sid != start_of(wf):
                add(f"expect.path starts at '{sid}', but {wf['id']} starts at "
                    f"'{start_of(wf)}'", "expect", str(entry))
                return
        else:
            psid, _, pbranch = previous.partition(":")
            routes = [t for b, t in graph.get(psid, []) if (b or "") == pbranch]
            if sid not in routes:
                add(f"expect.path goes {previous} -> {entry}, which is not a route",
                    "expect", str(entry))
                return
        previous = str(entry)
