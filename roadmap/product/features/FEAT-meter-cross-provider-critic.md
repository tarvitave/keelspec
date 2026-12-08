---
id: FEAT-meter-cross-provider-critic
title: Record the cross-provider critic's token usage and cost
status: idea
outcome: OUT-agent-changes-pass-risk-review
customer_impact: low
data: internal
reversible: true
acceptance:
  - "A run with --cross-provider records the cross-provider critic's token usage on the run record, as every station runner does."
  - "`keelspec runs` includes that usage in cost per run and cost per merged PR, priced from the config's price table, or reported as unknown without one."
---
The one gap left in FEAT-factory-metrics: the cross-provider lens calls its model
directly rather than through the station runner, so its tokens are not on the record
and cost per merged PR understates runs that use it.
