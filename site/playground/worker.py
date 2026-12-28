"""One playground action, run as its own process in one session's directory.

    python worker.py ACTION ROOT [ARGS...]

It prints one JSON object on stdout. The service starts a new process for every
action, so a slow or broken spec can only stall its own process, and the service
can kill it when the time limit passes.

Visitors can edit policies, agents, workflows and scenarios, but nothing here
executes what they wrote. Tool servers come from the TOOL- files and the servers
baked into the image, which the service never lets a visitor change. Budgets are
clamped below, whatever the visitor's files say.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import sys
from typing import Any

WORKFLOW = "WF-payment-exception"
APPROVER = "playground visitor"

# Ceilings for a live run. A visitor can lower an agent's budgets but not raise them.
AGENT_CEILING = {"max_steps": 20, "max_cost_usd": 0.50, "max_wall_seconds": 90,
                 "max_denials": 3}
MAX_AGENT_STEPS = 4          # agent steps in one workflow
MAX_VISITS = 3               # per step, whatever max_visits says


def _cli(root: pathlib.Path, *argv: str) -> tuple[int, str, str]:
    from keelspec.cli import main
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(["-C", str(root), *argv])
        except SystemExit as exc:          # argparse
            code = int(exc.code or 0)
    return code, out.getvalue(), err.getvalue()


def build(root: pathlib.Path) -> None:
    _cli(root, "build")


def validate(root: pathlib.Path) -> dict:
    build(root)
    _, out, err = _cli(root, "validate", "--json")
    try:
        return json.loads(out)
    except ValueError:
        return {"result": "fail", "errors": 1, "warnings": 0,
                "findings": [{"code": "", "severity": "error", "where": "",
                              "message": (err or out).strip()[:2000]}]}


def _load(root: pathlib.Path, ignore: tuple[str, ...] = ()) -> tuple[dict, dict]:
    from keelspec.config import load_config
    from keelspec.runtime.bundle import load_bundle
    build(root)
    return load_bundle(load_config(root / "product.config.yaml"), root, ignore=ignore)


def simulate(root: pathlib.Path) -> dict:
    from keelspec.runtime import simulate as sim
    from keelspec.runtime.bundle import BundleRefused
    try:
        bundle, prov = _load(root, ignore=("PAC-076",))
    except BundleRefused as exc:
        return {"refused": str(exc), "results": []}
    results = sim.simulate(bundle, prov)
    return {"model": sim.SCRIPTED_MODEL, "results": [
        {"scenario": r.scenario_id, "target": r.agent_id, "passed": r.passed,
         "outcome": r.outcome, "steps": r.steps, "failures": list(r.failures),
         "notes": list(r.notes)} for r in results]}


def inventory(root: pathlib.Path) -> dict:
    build(root)
    code, out, err = _cli(root, "inventory", "--format", "json")
    return json.loads(out) if code == 0 and out.strip() else {"error": err.strip()[:2000]}


def evidence(root: pathlib.Path) -> dict:
    build(root)
    _, out, err = _cli(root, "evidence")
    return json.loads(out) if out.strip().startswith("{") else {"error": err.strip()[:2000]}


def workflow(root: pathlib.Path) -> dict:
    """The workflow as declared, for drawing it. Read from the bundle as built."""
    build(root)
    from keelspec.workflows import moves_money
    data = json.loads((root / "build" / "product.generated.json").read_text(encoding="utf-8"))
    index = {k: {a["id"]: a for a in data.get(k) or [] if isinstance(a, dict) and "id" in a}
             for k in ("tools", "agents", "policies")}
    for wf in data.get("workflows") or []:
        if wf.get("id") == WORKFLOW:
            for step in wf.get("steps") or []:
                if isinstance(step, dict):
                    try:
                        step["_money"] = moves_money(step, index["tools"], index["agents"],
                                                     index["policies"])
                    except Exception:      # a malformed step is validate's job to report
                        step["_money"] = None
            return {"workflow": wf}
    return {"workflow": None}


# ── live runs ────────────────────────────────────────────────────────────────
def clamp(bundle: dict) -> str | None:
    """Hold a visitor's bundle to the playground's ceilings. A reason to refuse, or None."""
    for agent in bundle.get("agents", []):
        budgets = dict(agent.get("budgets") or {})
        for key, ceiling in AGENT_CEILING.items():
            value = budgets.get(key)
            budgets[key] = ceiling if not isinstance(value, (int, float)) else min(value, ceiling)
        agent["budgets"] = budgets
        # The playground's data is synthetic and no money can move, so a live run is
        # not critical work. A high-criticality agent makes FifeRouter pin the call
        # to in-infrastructure models, and it has none serving yet, so every such
        # call would fail. The visitor's spec keeps its criticality; only the live
        # run is sent as non-critical, and the page says so.
        if agent.get("criticality") == "high":
            agent["criticality"] = "medium"
    for flow in bundle.get("workflows", []):        # a decision step asks the model too
        if flow.get("criticality") == "high":
            flow["criticality"] = "medium"
    wf = next((w for w in bundle.get("workflows", []) if w["id"] == WORKFLOW), None)
    if wf is None:
        return f"there is no {WORKFLOW} to run"
    steps = wf.get("steps") or []
    if sum(1 for s in steps if isinstance(s, dict) and s.get("kind") == "agent") > MAX_AGENT_STEPS:
        return f"the playground runs at most {MAX_AGENT_STEPS} agent steps in a workflow"
    for s in steps:
        if isinstance(s, dict) and "max_visits" in s:
            s["max_visits"] = min(int(s.get("max_visits") or 1), MAX_VISITS)
    return None


def _runtime(root: pathlib.Path):
    from keelspec.runtime.mcp_client import MCPExecutor
    from keelspec.runtime.router_client import RouterClient, RouterSettings, RuntimeSettings
    settings = RuntimeSettings(RouterSettings(
        base_url=os.environ.get("PLAYGROUND_ROUTER_URL", "https://api.fiferouter.com/v1"),
        api_key_env="PLAYGROUND_FIFEROUTER_API_KEY",
        timeout_seconds=45.0,
        model=os.environ.get("PLAYGROUND_MODEL", "auto")), capture_content=False)
    return RouterClient(settings.router), MCPExecutor(root), settings


def _fail(root: pathlib.Path, run_id: str, outcome: str, why: str) -> dict:
    """Write a record for a run that could not start, so the page has something to show."""
    from keelspec.runtime.workflow import wf_dir
    d = wf_dir(root, run_id)
    d.mkdir(parents=True, exist_ok=True)
    rec = {"run_id": run_id, "workflow_id": WORKFLOW, "path": [], "steps": []}
    with contextlib.suppress(OSError, ValueError):      # keep the steps already taken
        rec = json.loads((d / "run.json").read_text(encoding="utf-8"))
    rec.update(outcome=outcome, error=why[:2000])
    (d / "run.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")
    return rec


def run(root: pathlib.Path, run_id: str, case_id: str, *, router=None, executor=None,
        settings=None, resume: bool = False) -> dict:
    from keelspec.runtime.agent import ApprovalPending
    from keelspec.runtime.bundle import BundleRefused
    from keelspec.runtime.fixtures import ToolError
    from keelspec.runtime.workflow import resume_workflow, run_workflow
    from keelspec.workflows import callable_ops
    try:
        bundle, prov = _load(root)
    except BundleRefused as exc:
        return _fail(root, run_id, "refused:invalid_spec", str(exc))
    why = clamp(bundle)
    if why:
        return _fail(root, run_id, "refused:playground_limit", why)
    own = router is None
    if own:
        router, executor, settings = _runtime(root)
    try:
        kw = {"root": root, "router": router, "executor": executor, "settings": settings,
              "prices": {}}
        if resume:
            result = resume_workflow(bundle, prov, run_id, **kw)
        else:
            wf = next(w for w in bundle["workflows"] if w["id"] == WORKFLOW)
            if hasattr(executor, "open"):
                tools = {t["id"]: t for t in bundle.get("tools", [])}
                agents = {a["id"]: a for a in bundle.get("agents", [])}
                for tool_id in sorted({op.split(".", 1)[0]
                                       for op in callable_ops(wf, tools, agents)}):
                    executor.open(tools[tool_id])
            result = run_workflow(bundle, prov, WORKFLOW, {"case_id": case_id},
                                  run_id=run_id, **kw)
        return result.record
    except ToolError as exc:
        return _fail(root, run_id, "error", str(exc))
    except (KeyError, ApprovalPending) as exc:
        if resume:
            return {"run_id": run_id, "error": str(exc).strip("'\"")}
        return _fail(root, run_id, "error", str(exc).strip("'\""))
    finally:
        if own and hasattr(executor, "close"):
            executor.close()


def decide(root: pathlib.Path, approval_run: str, step: int, decision: str) -> dict:
    from keelspec.runtime import approvals
    fn = approvals.approve if decision == "approve" else approvals.reject
    return fn(root, approval_run, step, APPROVER)


# ── what the page shows for a run ────────────────────────────────────────────
def status(root: pathlib.Path, run_id: str) -> dict:
    """The workflow record, the agent runs inside it and any pending approvals."""
    from keelspec.runtime import approvals, records
    from keelspec.runtime.workflow import wf_dir
    path = wf_dir(root, run_id) / "run.json"
    if not path.exists():
        return {"run_id": run_id, "outcome": "starting", "steps": [], "path": [],
                "agent_runs": {}, "pending": []}
    rec: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    agent_runs, pending = {}, []
    ids = [run_id] + [s["agent_run_id"] for s in rec.get("steps", []) if s.get("agent_run_id")]
    for rid in ids:
        if rid != run_id:
            with contextlib.suppress(OSError, ValueError):
                agent_runs[rid] = records.read(root, rid).to_dict()
        for req in (approvals.read(root, rid) or {}).get("requests", []):
            if req.get("status") == "pending":
                pending.append({"approval_run": rid, "step": req["step"],
                                "tool_id": req.get("tool_id"), "operation": req.get("operation"),
                                "approvers": req.get("approvers", []),
                                "policy_ids": req.get("policy_ids", [])})
    rec["agent_runs"] = agent_runs
    rec["pending"] = pending
    return rec


# ── the factory ──────────────────────────────────────────────────────────────
def _factory_dir() -> pathlib.Path:
    """Where factory_demo.py is: baked into the image, or the repository's copy.

    In the image this file is /app/worker.py, which has no grandparent directory, so
    the repository's path is only worked out when there is one."""
    here = pathlib.Path(__file__).resolve()
    candidates = [os.environ.get("PLAYGROUND_FACTORY", ""), "/app/factory-demo"]
    if len(here.parents) > 2:
        candidates.append(str(here.parents[2] / "examples" / "factory-demo"))
    for d in candidates:
        if d and (pathlib.Path(d) / "factory_demo.py").exists():
            return pathlib.Path(d)
    raise FileNotFoundError("factory_demo.py is not installed")


def factory(settings: Any) -> dict:
    """One run of the factory line with a visitor's settings.

    The settings are values, never commands: factory_demo checks every one and
    writes the config itself. The builder, critics and approver are scripted, so no
    model is called and no key is needed.
    """
    sys.path.insert(0, str(_factory_dir()))
    import factory_demo
    _, errors = factory_demo.check(settings)
    if errors:
        return {"refused": "; ".join(errors)}
    return factory_demo.run(settings)


def main(argv: list[str]) -> int:
    action, root = argv[0], pathlib.Path(argv[1]).resolve()
    if action == "factory":
        try:
            settings = json.loads(argv[2])
        except (IndexError, ValueError):
            settings = None
        print(json.dumps(factory(settings), default=str))
        return 0
    if action == "validate":
        out = validate(root)
    elif action == "simulate":
        out = simulate(root)
    elif action == "inventory":
        out = inventory(root)
    elif action == "evidence":
        out = evidence(root)
    elif action == "workflow":
        out = workflow(root)
    elif action in ("run", "resume"):
        try:
            out = run(root, argv[2], argv[3] if action == "run" else "",
                      resume=action == "resume")
        except Exception as exc:        # leave a record, whatever went wrong
            out = _fail(root, argv[2], "error", f"{type(exc).__name__}: {exc}")
            print(json.dumps(out, default=str))
            raise
    else:
        print(json.dumps({"error": f"unknown action {action}"}))
        return 2
    print(json.dumps(out, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
