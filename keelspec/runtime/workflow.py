"""Run a governed workflow for real: ``keelspec run WF-x '{"case_id": "88121"}'``.

The runner follows the workflow's own routes, exactly as ``simulate`` does, but with
real parts:

- ``agent`` steps are governed agent runs (``run_agent``): the same policies,
  budgets, redaction, approvals and content-free records as ``keelspec run AGENT-x``.
  If the agent pauses for an approval, the workflow pauses with it.
- ``decision`` steps ask the model, through the router, to pick one of the declared
  choices and fill the declared outputs. No tools are offered. A reply outside the
  choices stops the run: the workflow checks the choice, it does not trust it, and a
  refusal is never retried (I-9).
- ``tool`` steps call the real tool server through the executor.
- ``human`` steps write an approval request (``.keelspec/approvals/<run_id>.json``) and
  pause. A person approves or rejects it (``keelspec approvals approve|reject``) and
  the run is resumed (``keelspec run --resume <run_id>``). If the timeout has passed
  when the run is resumed and nobody decided, it takes the timeout route.

State lives in ``.keelspec/workflows/<run_id>/``. ``run.json`` is the record: step
ids, kinds, branches, outcomes and the ids of the agent runs inside it, never content
(I-8). ``state.json`` holds what later steps need to read (tool results, the model's
choice) so the run can resume; it is deleted when the run ends.
"""
from __future__ import annotations

import dataclasses
import datetime
import json
import pathlib
import re
import time
import uuid
from typing import Any

from .. import workflows as W
from . import approvals
from .agent import ApprovalPending, resume_agent, run_agent, system_prompt
from .fixtures import ToolError
from .policy import Unevaluable, condition_holds
from .router_client import RouterError, RouterRefusal, new_traceparent
from .workflow_sim import Stop, resolve

MAX_VISITS_TOTAL = 200
DECIDE = ("Decide this step. Reply with one JSON object and nothing else, of the form "
          '{"choice": <one of the choices>%s}. The choices are: %s.')


def decision_messages(bundle: dict, agent: dict, step: dict, data: dict) -> list[dict]:
    """What a ``decision`` step sends the model: the agent's instructions, the choices
    and the step's input. ``keelspec eval`` sends exactly the same."""
    outputs = [str(o) for o in step.get("outputs") or []]
    extra = "".join(f', "{o}": ...' for o in outputs)
    text = resolve(step["input"], data) if step.get("input") else \
        json.dumps(data["input"], sort_keys=True)
    return [
        {"role": "system", "content": system_prompt(bundle, agent)},
        {"role": "system", "content": DECIDE % (extra, ", ".join(map(str, step["choices"])))},
        {"role": "user", "content": str(text)},
    ]


def wf_dir(root: str | pathlib.Path, run_id: str) -> pathlib.Path:
    return pathlib.Path(root) / ".keelspec" / "workflows" / run_id


def is_workflow_run(root: str | pathlib.Path, run_id: str) -> bool:
    return (wf_dir(root, run_id) / "run.json").exists()


def _iso(t: float) -> str:
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _timeout_seconds(step: dict) -> float | None:
    timeout = step.get("timeout") if isinstance(step.get("timeout"), dict) else {}
    total = sum(float(timeout.get(k) or 0) * mult for k, mult in
                (("minutes", 60), ("hours", 3600), ("days", 86400))
                if isinstance(timeout.get(k), (int, float)) and not isinstance(timeout.get(k), bool))
    return total or None


@dataclasses.dataclass
class WorkflowResult:
    record: dict
    answer: str = ""

    @property
    def run_id(self) -> str:
        return self.record["run_id"]

    @property
    def outcome(self) -> str:
        return self.record["outcome"]


def parse_decision(text: str | None, choices: dict, outputs: list[str]) -> dict:
    """The model's reply as {choice, outputs...}; Stop when it is not one of the choices."""
    match = re.search(r"\{.*\}", text or "", re.S)
    try:
        data = json.loads(match.group(0)) if match else None
    except ValueError:
        data = None
    if not isinstance(data, dict) or data.get("choice") not in choices:
        raise Stop("invalid_choice")
    return {"choice": data["choice"], **{k: data[k] for k in outputs if k in data}}


class _Walk:
    def __init__(self, bundle: dict, provenance: dict, *, root, router, executor, settings,
                 prices=None, telemetry=None, clock=time.time):
        self.bundle, self.provenance = bundle, provenance
        self.root = pathlib.Path(root)
        self.router, self.executor, self.settings = router, executor, settings
        self.prices, self.telemetry, self.clock = prices or {}, telemetry, clock
        self.tools = {t["id"]: t for t in bundle.get("tools", [])}
        self.agents = {a["id"]: a for a in bundle.get("agents", [])}

    # ── persistence ──────────────────────────────────────────────────────────
    def _save(self, record: dict, state: dict | None) -> None:
        d = wf_dir(self.root, record["run_id"])
        d.mkdir(parents=True, exist_ok=True)
        (d / "run.json").write_text(json.dumps(record, indent=2, sort_keys=True) + "\n",
                                    encoding="utf-8", newline="\n")
        state_path = d / "state.json"
        if state is not None:
            state_path.write_text(json.dumps(state, default=str), encoding="utf-8", newline="\n")
        elif state_path.exists():
            state_path.unlink()

    def start(self, wf_id: str, inputs: dict, run_id: str | None = None) -> WorkflowResult:
        wf = next((w for w in self.bundle.get("workflows", []) if w["id"] == wf_id), None)
        if wf is None:
            raise KeyError(f"no workflow {wf_id!r} in the bundle")
        missing = [i for i in wf.get("inputs") or [] if i not in (inputs or {})]
        if missing:
            raise KeyError(f"{wf_id} needs inputs {missing}")
        run_id = run_id or f"wf-{uuid.uuid4().hex[:12]}"
        record = {"run_id": run_id, "workflow_id": wf_id, "started_at": _iso(self.clock()),
                  "ended_at": "", "outcome": "running", "path": [], "steps": [],
                  "bundle_sha256": self.provenance.get("bundle_sha256", ""),
                  "config_sha256": self.provenance.get("config_sha256", ""),
                  "git_commit": self.provenance.get("git_commit", "")}
        state = {"data": {"input": dict(inputs or {})}, "current": W.start_of(wf),
                 "visits": {}, "pending": None, "answer": ""}
        return self._go(wf, record, state)

    def resume(self, run_id: str) -> WorkflowResult:
        d = wf_dir(self.root, run_id)
        if not (d / "state.json").exists():
            raise KeyError(f"workflow run {run_id} is not paused")
        record = json.loads((d / "run.json").read_text(encoding="utf-8"))
        state = json.loads((d / "state.json").read_text(encoding="utf-8"))
        wf = next((w for w in self.bundle.get("workflows", [])
                   if w["id"] == record["workflow_id"]), None)
        if wf is None:
            raise KeyError(f"workflow {record['workflow_id']} is no longer in the bundle")
        return self._go(wf, record, state)

    # ── the walk ─────────────────────────────────────────────────────────────
    def _entry(self, record: dict, sid: str, kind: str, **fields) -> dict:
        entry = {"n": len(record["steps"]) + 1, "step": sid, "kind": kind, "branch": None,
                 "outcome": "ok", "agent_run_id": None, "tool_id": None, "operation": None,
                 "at": _iso(self.clock())}
        entry.update(fields)
        record["steps"].append(entry)
        return entry

    def _go(self, wf: dict, record: dict, state: dict) -> WorkflowResult:
        steps = W.step_map(wf)
        data = state["data"]
        try:
            while True:
                # Written before every step, so a run in progress can be watched and a
                # killed process still leaves a record of how far it got.
                self._save(record, state)
                sid = state["current"]
                if sid not in steps:
                    raise Stop(f"no_step:{sid}")
                step = steps[sid]
                kind = step.get("kind")
                pending = state.get("pending")
                resuming = pending is not None and pending.get("step") == sid
                if not resuming:
                    state["visits"][sid] = state["visits"].get(sid, 0) + 1
                    if sum(state["visits"].values()) > MAX_VISITS_TOTAL:
                        raise Stop("too_many_steps")
                    bound = step.get("max_visits")
                    if isinstance(bound, int) and state["visits"][sid] > bound:
                        raise Stop(f"max_visits:{sid}")
                branch, nxt = None, step.get("next")

                if kind == "agent":
                    if resuming:
                        result = resume_agent(self.bundle, self.provenance, pending["agent_run"],
                                              **self._agent_kw())
                        entry = record["steps"][pending["entry"] - 1]
                    else:
                        text = resolve(step["input"], data) if step.get("input") else \
                            json.dumps(data["input"], sort_keys=True)
                        result = run_agent(self.bundle, self.provenance, step["agent"],
                                           str(text), **self._agent_kw())
                        entry = self._entry(record, sid, kind, agent_run_id=result.record.run_id)
                    state["pending"] = None
                    entry["outcome"] = result.record.outcome
                    if result.record.outcome == "awaiting_approval":
                        state["pending"] = {"step": sid, "kind": "agent", "entry": entry["n"],
                                            "agent_run": result.record.run_id}
                        return self._pause(record, state)
                    state["answer"] = result.final_answer
                    data[sid] = {"answer": result.final_answer, "outcome": result.record.outcome}
                    if result.record.outcome != "completed":
                        raise Stop(f"stopped:{sid}:{result.record.outcome}")

                elif kind == "decision":
                    entry = self._entry(record, sid, kind)
                    made = self._decide(wf, step, data, record["run_id"], entry)
                    data[sid] = made
                    branch, nxt = str(made["choice"]), step["choices"][made["choice"]]
                    entry["branch"] = branch

                elif kind == "rule":
                    entry = self._entry(record, sid, kind)
                    conds = step["rule"] if isinstance(step["rule"], list) else [step["rule"]]
                    try:
                        holds = all(condition_holds(c, data) for c in conds)
                    except Unevaluable as exc:
                        entry["outcome"] = "error"
                        raise Stop(f"stopped:{sid}:unevaluable") from exc
                    branch = "then" if holds else "else"
                    entry["branch"], nxt = branch, step[branch]
                    data[sid] = {"result": holds}

                elif kind == "tool":
                    entry = self._entry(record, sid, kind, tool_id=step["tool"],
                                        operation=step["operation"])
                    args = resolve(step.get("args") or {}, data)
                    try:
                        out = self.executor.call(self.tools[step["tool"]], step["operation"], args)
                    except ToolError as exc:
                        entry["outcome"] = "error"
                        raise Stop(f"stopped:{sid}:tool_error") from exc
                    data[sid] = out if isinstance(out, dict) else {"result": out}

                elif kind == "human":
                    if not resuming:
                        entry = self._entry(record, sid, kind, outcome="pending")
                        approvals.request(self.root, record["run_id"], wf["id"], entry["n"],
                                          wf["id"], sid, [], step.get("approvers") or [])
                        state["pending"] = {"step": sid, "kind": "human", "entry": entry["n"],
                                            "requested_at": self.clock()}
                        return self._pause(record, state)
                    entry = record["steps"][pending["entry"] - 1]
                    req = approvals.pending(self.root, record["run_id"], entry["n"]) or {}
                    said = {"approved": "approved", "rejected": "rejected"}.get(req.get("status"))
                    if said is None:
                        limit = _timeout_seconds(step)
                        if limit is not None and self.clock() - pending["requested_at"] >= limit:
                            said = "timeout"
                        else:
                            raise ApprovalPending(
                                f"{sid} is waiting for {', '.join(step.get('approvers') or [])}: "
                                f"keelspec approvals approve|reject {record['run_id']} "
                                f"{entry['n']} --by NAME")
                    state["pending"] = None
                    branch = said
                    entry["branch"], entry["outcome"] = said, "ok"
                    data[sid] = {"decision": said, "by": req.get("approved_by") or ""}
                    nxt = (step.get("timeout") or {}).get("next") if said == "timeout" \
                        else step.get(said)
                    if nxt is None:
                        record["path"].append(W.label(sid, branch))
                        return self._finish(record, said, state)

                elif kind == "handoff":
                    self._entry(record, sid, kind)
                    record["path"].append(sid)
                    return self._finish(record, "handed_off", state)

                elif kind == "end":
                    self._entry(record, sid, kind)
                    record["path"].append(sid)
                    return self._finish(record, "completed", state)

                else:
                    raise Stop(f"unknown_kind:{sid}")

                record["path"].append(W.label(sid, branch))
                state["current"] = nxt
        except Stop as stop:
            if state["current"] in steps and (not record["path"] or
                                              record["path"][-1].split(":")[0] != state["current"]):
                record["path"].append(state["current"])
            return self._finish(record, str(stop), state)

    def _agent_kw(self) -> dict:
        kw = {"root": self.root, "router": self.router, "executor": self.executor,
              "settings": self.settings, "prices": self.prices}
        if self.telemetry is not None:
            kw["telemetry"] = self.telemetry
        return kw

    def _decide(self, wf: dict, step: dict, data: dict, run_id: str, entry: dict) -> dict:
        agent = self.agents.get(step["agent"]) or {}
        outputs = [str(o) for o in step.get("outputs") or []]
        choices = step["choices"]
        messages = decision_messages(self.bundle, agent, step, data)
        try:
            reply = self.router.chat(messages, [], concept=agent.get("concept") or "general.assist",
                                     session=run_id, critical=wf.get("criticality") == "high",
                                     traceparent=new_traceparent())
        except RouterRefusal as exc:
            entry["outcome"] = "refused"
            raise Stop(f"stopped:{step['id']}:refused:{exc.kind}") from exc
        except RouterError as exc:
            entry["outcome"] = "error"
            raise Stop(f"stopped:{step['id']}:router_error") from exc
        try:
            return parse_decision(reply.message.get("content"), choices, outputs)
        except Stop as exc:
            entry["outcome"] = "error"
            raise Stop(f"stopped:{step['id']}:invalid_choice") from exc

    def _pause(self, record: dict, state: dict) -> WorkflowResult:
        record["outcome"] = "awaiting_approval"
        self._save(record, state)
        return WorkflowResult(record, state.get("answer", ""))

    def _finish(self, record: dict, outcome: str, state: dict) -> WorkflowResult:
        record["outcome"] = outcome
        record["ended_at"] = _iso(self.clock())
        self._save(record, None)
        return WorkflowResult(record, state.get("answer", ""))


def run_workflow(bundle: dict, provenance: dict, wf_id: str, inputs: dict, *,
                 run_id: str | None = None, **kw: Any) -> WorkflowResult:
    """Start a workflow run. Keyword arguments as for ``run_agent`` (root, router,
    executor, settings, prices, telemetry), plus ``clock``."""
    return _Walk(bundle, provenance, **kw).start(wf_id, inputs, run_id)


def resume_workflow(bundle: dict, provenance: dict, run_id: str, **kw: Any) -> WorkflowResult:
    """Continue a paused workflow run: after an approval, a rejection, or a timeout."""
    return _Walk(bundle, provenance, **kw).resume(run_id)


def list_runs(root: str | pathlib.Path) -> list[dict]:
    out = []
    for path in sorted((pathlib.Path(root) / ".keelspec" / "workflows").glob("*/run.json")):
        try:
            out.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return sorted(out, key=lambda r: r.get("started_at", ""))
