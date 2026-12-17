"""Replay a workflow scenario offline: ``keelspec simulate`` for ``WF-`` artifacts.

The walk follows the workflow's own routes, one step at a time:

- ``agent`` steps run through the real agent loop (policies, budgets, redaction, run
  records), with the scripted model and the scenario's tool fixtures, exactly as an
  agent scenario does;
- ``tool`` steps call the fixture for ``tool.operation`` with their resolved ``args``;
- ``rule`` steps evaluate their condition on the data so far;
- ``decision`` and ``human`` steps take the scenario's scripted ``decisions`` and
  ``approvals``. A decision outside the declared choices stops the run: the workflow
  checks the model's choice, it does not trust it.

The result is the path taken (``classify:repair``, ``approve-repair:approved`` ...),
checked against ``expect.path``. This is a simulator, not the workflow runner: it
keeps no state on disk and never waits for a person.

``keelspec eval`` walks the same way with a ``live`` model: agent steps and decision
steps then go to the real router, while tools still answer from fixtures and human
steps still take the scripted approvals.
"""
from __future__ import annotations

import collections
import dataclasses
import json
import tempfile
from collections.abc import Callable
from typing import Any

from .. import workflows as W
from .agent import run_agent
from .fixtures import FixtureExecutor, ToolError
from .policy import Unevaluable, condition_holds
from .router_client import RuntimeSettings
from .telemetry import Telemetry

MAX_VISITS_TOTAL = 200


class Stop(Exception):
    """The walk cannot go on; the message becomes the outcome."""


def resolve(value: Any, state: dict) -> Any:
    """Fill ``{step.field}`` references from the data so far. A string that is only
    a reference keeps the referenced value's type."""
    if isinstance(value, dict):
        return {k: resolve(v, state) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, state) for v in value]
    if not isinstance(value, str):
        return value

    def lookup(src: str, field: str) -> Any:
        data: Any = state.get(src)
        for part in field.split("."):
            if isinstance(data, dict) and part in data:
                data = data[part]
            else:
                raise Stop(f"unresolved:{src}.{field}")
        return data

    whole = W.REF.fullmatch(value)
    if whole:
        return lookup(*whole.groups())
    return W.REF.sub(lambda m: str(lookup(m.group(1), m.group(2))), value)


def _input_text(scn_input: Any) -> str:
    if isinstance(scn_input, str):
        return scn_input
    if isinstance(scn_input, dict) and isinstance(scn_input.get("text"), str):
        return scn_input["text"]
    return json.dumps(scn_input, sort_keys=True)


@dataclasses.dataclass
class Live:
    """A real model for ``keelspec eval``. ``executor`` answers tools (from fixtures);
    ``on_record`` receives each agent run's record, ``on_reply`` each decision reply,
    so the caller can count tokens and cost."""
    router: Any
    executor: Any
    prices: dict
    telemetry: Any
    on_record: Callable[[Any], None]
    on_reply: Callable[[Any], None]


def _decide_live(bundle: dict, wf: dict, step: dict, sid: str, state: dict, live: Live) -> dict:
    from .router_client import RouterError, RouterRefusal, new_traceparent
    from .workflow import decision_messages, parse_decision
    agent = next((a for a in bundle.get("agents", []) if a["id"] == step.get("agent")), {})
    outputs = [str(o) for o in step.get("outputs") or []]
    try:
        reply = live.router.chat(decision_messages(bundle, agent, step, state), [],
                                 concept=agent.get("concept") or "general.assist",
                                 session=f"eval-{sid}", critical=wf.get("criticality") == "high",
                                 traceparent=new_traceparent())
    except RouterRefusal as exc:
        raise Stop(f"stopped:{sid}:refused:{exc.kind}") from exc
    except RouterError as exc:
        raise Stop(f"stopped:{sid}:router_error") from exc
    live.on_reply(reply)
    try:
        return parse_decision(reply.message.get("content"), step.get("choices") or {}, outputs)
    except Stop as exc:
        raise Stop(f"stopped:{sid}:invalid_choice") from exc


def walk(bundle: dict, provenance: dict, wf: dict, scn: dict, live: Live | None = None) -> dict:
    """Walk ``wf`` with ``scn``'s fixtures and scripts. Returns the path, the tool
    operations that ran, the outcome and the last agent answer."""
    tools = {t["id"]: t for t in bundle.get("tools", [])}
    steps = W.step_map(wf)
    fixtures = scn.get("fixtures") or {}
    decisions = scn.get("decisions") or {}
    approvals = scn.get("approvals") or {}
    scn_input = scn.get("input")
    state: dict[str, Any] = {"input": scn_input if isinstance(scn_input, dict) else {}}
    path: list[str] = []
    executed: list[str] = []
    visits: collections.Counter = collections.Counter()
    answer = ""
    current = W.start_of(wf)
    outcome = "completed"

    try:
        while True:
            if current not in steps:
                raise Stop(f"no_step:{current}")
            step = steps[current]
            visits[current] += 1
            if sum(visits.values()) > MAX_VISITS_TOTAL:
                raise Stop("too_many_steps")
            bound = step.get("max_visits")
            if isinstance(bound, int) and visits[current] > bound:
                raise Stop(f"max_visits:{current}")
            kind, branch, nxt = step.get("kind"), None, step.get("next")

            if kind == "agent":
                text = resolve(step["input"], state) if step.get("input") else _input_text(scn_input)
                with tempfile.TemporaryDirectory(prefix="keelspec-wfsim-") as tmp:
                    if live is None:
                        from .simulate import ScriptedModel
                        result = run_agent(bundle, provenance, step["agent"], str(text),
                                           root=tmp, router=ScriptedModel(bundle, step["agent"]),
                                           executor=FixtureExecutor(fixtures),
                                           settings=RuntimeSettings(), prices={},
                                           telemetry=Telemetry(simulated=True))
                    else:
                        result = run_agent(bundle, provenance, step["agent"], str(text),
                                           root=tmp, router=live.router, executor=live.executor,
                                           settings=RuntimeSettings(), prices=live.prices,
                                           telemetry=live.telemetry)
                        live.on_record(result.record)
                executed += [f"{s.tool_id}.{s.operation}" for s in result.record.steps
                             if s.kind == "tool"]
                answer = result.final_answer
                state[current] = {"answer": answer, "outcome": result.record.outcome}
                if result.record.outcome != "completed":
                    path.append(current)
                    raise Stop(f"stopped:{current}:{result.record.outcome}")
            elif kind == "tool":
                args = resolve(step.get("args") or {}, state)
                key = f"{step['tool']}.{step['operation']}"
                try:
                    data = (live.executor if live else FixtureExecutor(fixtures)).call(
                        tools[step["tool"]], step["operation"], args)
                except ToolError as exc:
                    path.append(current)
                    raise Stop(f"stopped:{current}:tool_error") from exc
                executed.append(key)
                state[current] = data if isinstance(data, dict) else {"result": data}
            elif kind == "rule":
                conds = step["rule"] if isinstance(step["rule"], list) else [step["rule"]]
                try:
                    holds = all(condition_holds(c, state) for c in conds)
                except Unevaluable as exc:
                    path.append(current)
                    raise Stop(f"stopped:{current}:unevaluable") from exc
                branch = "then" if holds else "else"
                state[current] = {"result": holds}
                nxt = step[branch]
            elif kind == "decision" and live is not None:
                try:
                    made = _decide_live(bundle, wf, step, current, state, live)
                except Stop:
                    path.append(current)
                    raise
                state[current] = made
                branch, nxt = str(made["choice"]), (step.get("choices") or {})[made["choice"]]
            elif kind == "decision":
                made = decisions.get(current)
                if made is None:
                    raise Stop(f"no_decision:{current}")
                choice = made.get("choice") if isinstance(made, dict) else made
                choices = step.get("choices") or {}
                if choice not in choices:
                    path.append(current)
                    raise Stop(f"stopped:{current}:invalid_choice")
                extra = {k: v for k, v in made.items() if k != "choice"} \
                    if isinstance(made, dict) else {}
                state[current] = {"choice": choice, **extra}
                branch, nxt = str(choice), choices[choice]
            elif kind == "human":
                said = approvals.get(current)
                if said is None:
                    raise Stop(f"no_approval:{current}")
                branch = said
                state[current] = {"decision": said, "by": "scenario"}
                nxt = (step.get("timeout") or {}).get("next") if said == "timeout" \
                    else step.get(said)
                if nxt is None:
                    path.append(W.label(current, branch))
                    outcome = said
                    break
            elif kind == "handoff":
                path.append(current)
                outcome = "handed_off"
                break
            elif kind == "end":
                path.append(current)
                break
            else:
                raise Stop(f"unknown_kind:{current}")

            path.append(W.label(current, branch))
            current = nxt
    except Stop as stop:
        outcome = str(stop)
    return {"path": path, "executed": executed, "outcome": outcome, "answer": answer}


def check(expect: dict, walked: dict) -> list[str]:
    """Every expectation the walk does not meet; empty means pass."""
    expect = expect if isinstance(expect, dict) else {}
    failures = []
    want = expect.get("path")
    if isinstance(want, list) and [str(p) for p in want] != walked["path"]:
        failures.append(f"path: expected {' -> '.join(map(str, want))}, took "
                        f"{' -> '.join(walked['path']) or 'nothing'}")
    for call in _list(expect.get("must_call")):
        if call not in walked["executed"]:
            failures.append(f"must_call: {call} did not run")
    for call in _list(expect.get("must_not_call")):
        if call in walked["executed"]:
            failures.append(f"must_not_call: {call} ran")
    outcome = expect.get("outcome")
    if outcome and walked["outcome"] != outcome:
        failures.append(f"outcome: expected {outcome}, got {walked['outcome']}")
    return failures


def _list(value: Any) -> list:
    return value if isinstance(value, list) else [value] if value is not None else []
