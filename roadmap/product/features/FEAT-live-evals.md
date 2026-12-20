---
id: FEAT-live-evals
title: "`keelspec eval`: run the scenarios against a real model and report how often they pass"
status: building
outcome: OUT-governed-agents-reach-production
customer_impact: high
data: internal
reversible: true
acceptance:
  - "`keelspec eval [AGENT-x | WF-x | SCN-x] --runs N` runs each selected scenario N times against the model configured in keelspec.runtime.yaml. It refuses to start when router.base_url is not set, as `run` does."
  - "Tools always answer from the scenario's fixtures. No tool server is opened, so an eval can never cause a side effect. A call the fixtures do not cover is reported as a fixture gap, by tool and operation, and not as a model failure."
  - "Workflow scenarios use the real model for agent and decision steps. Human steps still take the scripted approvals, so an eval never asks for or records a real approval."
  - "The scenario's existing `expect` checks are applied to every run by the same code `simulate` uses. A `must_not_call` breach in any single run fails the scenario, whatever its pass rate."
  - "Other `expect` checks pass when the share of passing runs reaches the scenario's `eval.min_pass_rate`, which defaults to 1.0. The report gives the count as well as the rate, such as 4 of 5."
  - "A `judge` rubric is scored by a separately configured model and reported beside the result. It never changes the verdict or the exit code (I-2)."
  - "A router refusal is never retried (I-9). Refusals, timeouts and router errors make a run inconclusive. Inconclusive runs count as neither pass nor fail, and a scenario with any of them cannot report a pass."
  - "Before the first model call the command prints how many runs it will make. `--max-cost-usd` stops the eval when recorded cost reaches it, and is refused when the config has no price for the model, because the limit could not be enforced."
  - "The result records the served model, bundle digest, scenario digests, run counts, token use and cost. It holds no prompt, completion or tool argument (I-8)."
  - "`--baseline <file>` compares with an earlier result and lists the scenarios whose pass rate fell. It says so when the served model or a scenario digest differs between the two."
  - "`keelspec validate` and `keelspec simulate` stay offline and unchanged. An eval result does not satisfy PAC-076; only passing simulation evidence does."
---
**The gap.** `keelspec simulate` uses a scripted model that obeys every instruction it
finds. That proves the policy holds against the worst case. It says nothing about
whether the agent does its job with the model a team will really deploy. Scenarios can
already carry a `judge` rubric, and today `simulate` only notes that it was not run.

**Why two commands.** `simulate` is free, offline and gives the same answer every time,
so it can be a required check. `eval` costs money, needs a key and varies from run to
run. Keeping them apart keeps the required check trustworthy.

**What it can claim.** A result describes one model, one bundle and a small number of
runs. Five passes out of five is not proof of reliability, so the report shows the
counts and never prints a general score for the agent.

**Out of scope for the first version.** Scoring production traffic, building scenarios
from captured runs (run records hold no content, so there is nothing to build from
unless capture is on), hosted datasets, and a web page for comparing experiments.

**Open questions.** The first version takes the simpler answer to each, and either
can change without breaking a result file.

1. Should `eval.min_pass_rate` live in the scenario, as written here, or per agent risk
   tier? *Built: in the scenario.*
2. Does a model-risk reviewer want eval results inside `keelspec evidence`, clearly
   labelled as non-deterministic, or kept in a separate file? *Built: a separate file,
   `.keelspec/evals/eval-<time>.json`, which says it does not satisfy PAC-076.*
