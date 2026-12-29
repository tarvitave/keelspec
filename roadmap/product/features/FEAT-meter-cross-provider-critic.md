---
id: FEAT-meter-cross-provider-critic
title: Record the cross-provider critic's token usage and cost
status: idea
outcome: OUT-agent-changes-pass-risk-review
customer_impact: low
data: internal
reversible: true
acceptance:
  - "A run with `--cross-provider` (in `keelspec orchestrate` and `keelspec line`) adds one entry to the run record's `usage` for each call the critic makes, in the same shape as every station's: `station: ST-06`, `phase: Verify`, `lens: cross-provider`, the model id the call used, and `input_tokens` and `output_tokens` read from the response's `usage` (OpenAI `prompt_tokens` and `completion_tokens`)."
  - "When the response reports its own cost in USD, the entry records it as `total_cost_usd` and `keelspec runs` takes it at its word, as it does for external builders. Otherwise the entry is priced from `prices` in product.config.yaml under the model id as the critic sent it (for example `openai/gpt-4o`)."
  - "A run whose critic call has no price and no reported cost is counted as unpriced in `keelspec runs`, never priced at zero or guessed, the same rule as for any other call."
  - "A call that returned a response but whose verdict could not be parsed still records its tokens, because they were spent. A call that never returned (network error, timeout) records an entry marked `unmetered: true` with no tokens; it does not make the run unpriced, and `keelspec runs` reports how many unmetered calls the window had."
  - "Without `--cross-provider`, or with `OPENROUTER_API_KEY` unset, the run record is unchanged: no entry, no field."
  - "`keelspec runs` reports cost per run and cost per merged PR with the critic's calls included, and splits Verify's cost into the native lenses and the cross-provider critic, so a team can see what the independence costs."
  - "The usage entry holds the model id, token counts, cost and the `unmetered` flag only; never the prompt, the response or the verdict text (I-8)."
---
**Why.** FEAT-factory-metrics left one gap: the cross-provider critic calls OpenRouter
itself (`CrossProviderLens` in `keelspec/runners.py`) instead of going through the station
runner, so its tokens never reach the run record. Cost per merged PR understates every run
that uses it. That matters more since 1.9.0, because the default line now runs six native
critics and a team deciding whether to add the seventh needs its cost on the record.

**Already exists.** The usage shape and `openai_usage()` in `keelspec/runners.py`, the
per-call pricing in `keelspec/metrics.py` (`_call_cost`, which already honours a reported
`total_cost_usd` and prices cache tokens), the `prices` table in product.config.yaml, and
the thread-safe usage collector in `keelspec/orchestration.py` that Verify's fan-out uses.

**How.** `CrossProviderLens.verdict` returns `_usage` the way the station runners do, and
the Verify fan-out collects it under the existing lock with `lens: cross-provider` added.
No new dependency.

**Open questions.**
1. Ask OpenRouter to report the cost of each call, and record that, or price only from
   the `prices` table? A reported cost is exact and needs no table entry; the table keeps
   every number one the team supplied.
2. Should an unmetered call (one that timed out) make the run unpriced instead of being
   counted separately? Unpriced is stricter, but one flaky call would then hide the cost
   of the whole run.
