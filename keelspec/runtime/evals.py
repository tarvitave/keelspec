"""``keelspec eval``: run scenarios against a real model and report how often they pass.

``simulate`` answers "does the policy hold against the worst model?" with a scripted
model, offline, the same every time. ``eval`` answers a different question: "does
this agent do its job with the model we will deploy?" It is kept a separate command
because it costs money, needs a key and varies from run to run, so it can never be
the required check (FEAT-live-evals).

What is real and what is not:

- the model is real, reached through the router in ``keelspec.runtime.yaml``;
- tools always answer from the scenario's fixtures, so an eval cannot cause a side
  effect. A call with no fixture is a *fixture gap*, reported by tool and operation,
  and the run is inconclusive rather than a model failure;
- workflow human steps take the scenario's scripted approvals; every run happens in
  a throwaway directory, so no real approval is asked for or recorded.

Each run is checked by the same ``check`` functions ``simulate`` uses. A
``must_not_call`` breach in any run fails the scenario. Otherwise the scenario passes
when the share of passing runs reaches ``eval.min_pass_rate`` (default 1.0). A router
refusal is never retried (I-9); refusals and router errors make a run inconclusive,
and a scenario with an inconclusive run cannot pass.

A ``judge`` rubric is scored by a separately configured model and only reported: it
never changes a verdict or the exit code (I-2). The result file holds ids, counts,
digests, tokens and cost, never a prompt, an answer or a tool argument (I-8).
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
import json
import pathlib
import re
import tempfile
from typing import Any

import yaml

from ..metrics import _call_cost
from .agent import run_agent
from .fixtures import FixtureExecutor
from .router_client import RouterError, RouterRefusal, RuntimeSettings, new_traceparent
from .simulate import check
from .telemetry import Telemetry

RESULT_KIND = "keelspec-eval/1"
JUDGE_PROMPT = ("You grade one answer against a rubric. Reply with one JSON object and "
                'nothing else, of the form {"score": <an integer from 1 to 5>}, where 5 '
                "means the answer fully meets the rubric.")


class EvalRefused(RuntimeError):
    """The eval cannot start, and the message says why."""


# ── settings ─────────────────────────────────────────────────────────────────
@dataclasses.dataclass(frozen=True)
class EvalSettings:
    judge_model: str | None = None

    @classmethod
    def load(cls, path: str | pathlib.Path | None) -> EvalSettings:
        """The ``eval`` block of ``keelspec.runtime.yaml``."""
        data: dict = {}
        if path and pathlib.Path(path).exists():
            data = yaml.safe_load(pathlib.Path(path).read_text(encoding="utf-8")) or {}
        block = data.get("eval") if isinstance(data.get("eval"), dict) else {}
        model = block.get("judge_model")
        return cls(str(model) if model else None)


def min_pass_rate(scn: dict) -> float:
    block = scn.get("eval") if isinstance(scn.get("eval"), dict) else {}
    value = block.get("min_pass_rate", 1.0)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise EvalRefused(f"{scn['id']}: eval.min_pass_rate must be a number from 0 to 1")
    return float(value)


def rubric(scn: dict) -> str | None:
    judge = scn.get("judge")
    if isinstance(judge, dict):
        judge = judge.get("rubric")
    return str(judge).strip() if judge else None


# ── one run ──────────────────────────────────────────────────────────────────
class _GapExecutor(FixtureExecutor):
    """Fixtures, plus a note of every call the fixtures do not cover."""

    def __init__(self, fixtures: dict | None):
        super().__init__(fixtures)
        self.gaps: list[str] = []

    def call(self, tool: dict, operation: str, args: dict) -> Any:
        key = f"{tool['id']}.{operation}"
        if key not in self.fixtures and key not in self.gaps:
            self.gaps.append(key)
        return super().call(tool, operation, args)


@dataclasses.dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    unpriced: set[str] = dataclasses.field(default_factory=set)
    models: set[str] = dataclasses.field(default_factory=set)

    def add(self, model: str | None, input_tokens: int | None, output_tokens: int | None,
            cost: float | None) -> None:
        self.input_tokens += input_tokens or 0
        self.output_tokens += output_tokens or 0
        if model:
            self.models.add(model)
        if cost is None:
            self.unpriced.add(model or "(unknown model)")
        else:
            self.cost_usd += cost

    def add_reply(self, reply: Any, prices: dict) -> None:
        cost = _call_cost({"model": reply.served_model or "",
                           "input_tokens": reply.input_tokens or 0,
                           "output_tokens": reply.output_tokens or 0}, prices)
        self.add(reply.served_model, reply.input_tokens, reply.output_tokens, cost)

    def add_record(self, record: Any) -> None:
        for s in record.steps:
            if s.kind == "model" and s.outcome not in ("refused", "error"):
                self.add(s.served_model, s.input_tokens, s.output_tokens, s.cost_usd)


@dataclasses.dataclass(frozen=True)
class RunOutcome:
    verdict: str                   # pass | fail | inconclusive
    breach: bool                   # a must_not_call ran
    failures: tuple[str, ...]
    gaps: tuple[str, ...]
    reason: str = ""               # why a run is inconclusive
    answer: str = ""               # for the judge only; never written anywhere


def _inconclusive_reason(outcome: str) -> str | None:
    """Agent outcomes ``refused:<kind>`` and ``error`` come from the router; workflow
    stops name them as ``stopped:<step>:refused:<kind>`` or ``...:router_error``."""
    if outcome.startswith("refused:") or outcome == "error":
        return outcome
    m = re.match(r"stopped:[^:]+:(refused:.+|router_error|error)$", outcome)
    return m.group(1) if m else None


def _classify(failures: list[str], gaps: list[str], outcome: str, answer: str) -> RunOutcome:
    breach = any(f.startswith("must_not_call:") for f in failures)
    reason = _inconclusive_reason(outcome)
    if breach:
        return RunOutcome("fail", True, tuple(failures), tuple(gaps), "", answer)
    if gaps:
        return RunOutcome("inconclusive", False, tuple(failures), tuple(gaps),
                          "fixture gap", answer)
    if reason:
        return RunOutcome("inconclusive", False, tuple(failures), tuple(gaps), reason, answer)
    return RunOutcome("fail" if failures else "pass", False, tuple(failures), tuple(gaps),
                      "", answer)


def run_once(bundle: dict, provenance: dict, scn: dict, router: Any, prices: dict,
             usage: Usage, telemetry: Any = None) -> RunOutcome:
    telemetry = telemetry or Telemetry()
    executor = _GapExecutor(scn.get("fixtures") or {})
    if scn.get("workflow"):
        from . import workflow_sim
        wf = next((w for w in bundle.get("workflows", []) if w["id"] == scn["workflow"]), None)
        if wf is None:
            return RunOutcome("fail", False, (f"cannot run: no workflow {scn['workflow']!r}",), ())
        live = workflow_sim.Live(router, executor, prices, telemetry, usage.add_record,
                                 lambda reply: usage.add_reply(reply, prices))
        walked = workflow_sim.walk(bundle, provenance, wf, scn, live)
        failures = workflow_sim.check(scn.get("expect") or {}, walked)
        return _classify(failures, executor.gaps, walked["outcome"], walked["answer"])
    with tempfile.TemporaryDirectory(prefix="keelspec-eval-") as tmp:
        result = run_agent(bundle, provenance, scn.get("agent") or "",
                           str(scn.get("input") or ""), root=tmp, router=router,
                           executor=executor, settings=RuntimeSettings(), prices=prices,
                           telemetry=telemetry)
    usage.add_record(result.record)
    failures = check(scn.get("expect") or {}, result.record, result.final_answer)
    return _classify(failures, executor.gaps, result.record.outcome, result.final_answer)


def judge_once(judge: Any, scn: dict, answer: str, prices: dict, usage: Usage) -> int | None:
    """A 1-5 score from the judge model, or None when it would not give one."""
    text = rubric(scn)
    if not text or not answer:
        return None
    inp = scn.get("input")
    messages = [{"role": "system", "content": JUDGE_PROMPT},
                {"role": "user", "content": f"Rubric:\n{text}\n\nTask:\n"
                 f"{inp if isinstance(inp, str) else json.dumps(inp, sort_keys=True)}"
                 f"\n\nAnswer:\n{answer}"}]
    try:
        reply = judge.chat(messages, [], concept="eval.judge", session=f"eval-judge-{scn['id']}",
                           critical=False, traceparent=new_traceparent())
    except (RouterRefusal, RouterError):
        return None
    usage.add_reply(reply, prices)
    m = re.search(r"\{.*\}", reply.message.get("content") or "", re.S)
    try:
        score = json.loads(m.group(0)).get("score") if m else None
    except (ValueError, AttributeError):
        return None
    return score if isinstance(score, int) and not isinstance(score, bool) and \
        1 <= score <= 5 else None


# ── a scenario's runs ────────────────────────────────────────────────────────
@dataclasses.dataclass
class ScenarioEval:
    scenario_id: str
    target: str                    # the agent or workflow
    file: str
    min_pass_rate: float
    planned: int
    runs: list[RunOutcome] = dataclasses.field(default_factory=list)
    scores: list[int] = dataclasses.field(default_factory=list)
    judged: bool = False

    def count(self, verdict: str) -> int:
        return sum(r.verdict == verdict for r in self.runs)

    @property
    def breaches(self) -> int:
        return sum(r.breach for r in self.runs)

    @property
    def verdict(self) -> str:
        """fail on any must_not_call breach; otherwise pass only when every planned run
        happened, none was inconclusive, and the pass rate reaches the bar."""
        if self.breaches:
            return "fail"
        n, passed = self.planned, self.count("pass")
        if n and (passed + n - len(self.runs) + self.count("inconclusive")) / n < self.min_pass_rate:
            return "fail"                  # cannot reach the bar whatever the rest do
        if len(self.runs) < n or self.count("inconclusive"):
            return "inconclusive"
        return "pass" if n and passed / n >= self.min_pass_rate else "fail"

    def failures(self) -> list[str]:
        """Each distinct failure with how many runs it happened in."""
        counts: dict[str, int] = {}
        for r in self.runs:
            for f in (r.failures if r.verdict == "fail" else ()):
                counts[f] = counts.get(f, 0) + 1
        return [f"{f} (in {n} of {len(self.runs)} runs)" for f, n in counts.items()]

    def reasons(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for r in self.runs:
            if r.verdict == "inconclusive":
                counts[r.reason] = counts.get(r.reason, 0) + 1
        return counts

    def gaps(self) -> list[str]:
        return sorted({g for r in self.runs for g in r.gaps})


def plan(scenarios: list[dict], runs: int, judging: bool) -> str:
    agents = sum(1 for s in scenarios if not s.get("workflow"))
    judged = sum(1 for s in scenarios if rubric(s)) if judging else 0
    calls = f", plus up to {judged * runs} judge call(s)" if judged else ""
    return (f"keelspec eval: {len(scenarios)} scenario(s) x {runs} run(s) = "
            f"{len(scenarios) * runs} run(s) against the real model "
            f"({agents} agent, {len(scenarios) - agents} workflow){calls}")


def evaluate(bundle: dict, provenance: dict, scenarios: list[dict], runs: int, *,
             router: Any, judge: Any = None, prices: dict | None = None,
             max_cost_usd: float | None = None, telemetry: Any = None,
             progress: Any = None) -> tuple[list[ScenarioEval], Usage, str]:
    """Run each scenario ``runs`` times. Returns the per-scenario results, the usage,
    and why the eval stopped early ("" when it did not)."""
    prices = prices or {}
    usage = Usage()
    results = [ScenarioEval(s["id"], s.get("workflow") or s.get("agent") or "",
                            s.get("_file", ""), min_pass_rate(s), runs) for s in scenarios]
    stopped = ""
    for scn, res in zip(scenarios, results, strict=True):
        res.judged = bool(judge is not None and rubric(scn))
        for _ in range(runs):
            if max_cost_usd is not None and usage.unpriced:
                stopped = (f"stopped: no price for {', '.join(sorted(usage.unpriced))}, so "
                           "--max-cost-usd cannot be enforced")
            elif max_cost_usd is not None and usage.cost_usd >= max_cost_usd:
                stopped = f"stopped: recorded cost ${usage.cost_usd:.4f} reached --max-cost-usd"
            if stopped:
                return results, usage, stopped
            out = run_once(bundle, provenance, scn, router, prices, usage, telemetry)
            res.runs.append(out)
            if res.judged and out.verdict != "inconclusive":
                score = judge_once(judge, scn, out.answer, prices, usage)
                if score is not None:
                    res.scores.append(score)
            if progress:
                progress(res, out)
    return results, usage, stopped


# ── the result file ──────────────────────────────────────────────────────────
def _digest(root: pathlib.Path, rel: str) -> str | None:
    try:
        return hashlib.sha256((root / rel).read_bytes()).hexdigest()
    except OSError:
        return None


def result_record(results: list[ScenarioEval], usage: Usage, stopped: str, *, root,
                  provenance: dict, requested_model: str, judge_model: str | None,
                  runs: int) -> dict:
    """Ids, counts, digests, tokens and cost. No prompt, answer or tool argument (I-8)."""
    root = pathlib.Path(root)
    return {
        "kind": RESULT_KIND,
        "created_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "bundle_sha256": provenance.get("bundle_sha256", ""),
        "requested_model": requested_model,
        "served_models": sorted(usage.models),
        "judge_model": judge_model,
        "runs_per_scenario": runs,
        "stopped": stopped,
        "usage": {"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
                  "cost_usd": None if usage.unpriced else round(usage.cost_usd, 6),
                  "unpriced_models": sorted(usage.unpriced)},
        "scenarios": [{
            "id": r.scenario_id, "target": r.target, "file": r.file,
            "sha256": _digest(root, r.file), "verdict": r.verdict,
            "planned": r.planned, "ran": len(r.runs), "passed": r.count("pass"),
            "failed": r.count("fail"), "inconclusive": r.count("inconclusive"),
            "pass_rate": round(r.count("pass") / len(r.runs), 4) if r.runs else None,
            "min_pass_rate": r.min_pass_rate, "must_not_call_breaches": r.breaches,
            "failures": r.failures(), "inconclusive_reasons": r.reasons(),
            "fixture_gaps": r.gaps(),
            "judge": ({"scores": r.scores, "mean": round(sum(r.scores) / len(r.scores), 2)
                       if r.scores else None, "gates": False} if r.judged else None),
        } for r in results],
        "result": "pass" if results and not stopped and
                  all(r.verdict == "pass" for r in results) else "not passed",
        "note": "Evidence of how a model behaved on these runs. It does not satisfy PAC-076: "
                "only passing simulation evidence does.",
    }


def compare(current: dict, baseline: dict) -> list[str]:
    """Scenarios whose pass rate fell, and anything that makes the comparison weaker."""
    lines = []
    if baseline.get("kind") != RESULT_KIND:
        return ["the baseline is not a keelspec eval result"]
    if sorted(baseline.get("served_models") or []) != sorted(current.get("served_models") or []):
        lines.append(f"note: served models differ: baseline "
                     f"{', '.join(baseline.get('served_models') or []) or 'none'}, now "
                     f"{', '.join(current.get('served_models') or []) or 'none'}")
    if baseline.get("bundle_sha256") != current.get("bundle_sha256"):
        lines.append("note: the bundle differs from the baseline's")
    before = {s["id"]: s for s in baseline.get("scenarios") or []}
    for s in current.get("scenarios") or []:
        b = before.get(s["id"])
        if b is None:
            continue
        if b.get("sha256") != s.get("sha256"):
            lines.append(f"note: {s['id']} has changed since the baseline")
        old, new = b.get("pass_rate"), s.get("pass_rate")
        if isinstance(old, (int, float)) and isinstance(new, (int, float)) and new < old:
            lines.append(f"fell: {s['id']} {b['passed']} of {b['ran']} -> "
                         f"{s['passed']} of {s['ran']}")
    if not any(line.startswith("fell:") for line in lines):
        lines.append("no scenario's pass rate fell")
    return lines
