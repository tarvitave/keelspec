---
id: FEAT-slop-signals
title: "Slop signals: measure duplication, hidden failures and hollow tests in every change"
status: shipped
outcome: OUT-agent-changes-pass-risk-review
nfrs: [NFR-evidence-not-supplied-by-the-change]
customer_impact: high
data: internal
reversible: true
acceptance:
  - "The gate computes slop signals from the change's diff, deterministically and without a model: duplicated blocks added (a run of at least `min_lines` normalised lines, default 6, that already exists elsewhere in the repository or appears twice in the change); catch-all handlers and stubs added (in Python `except:` or `except Exception` whose body only passes, logs or returns a default, `pass`-only bodies, `NotImplementedError`, `TODO`/`FIXME`; in JavaScript and TypeScript empty `catch` blocks and the same markers); test functions deleted; assertions removed from or weakened in an existing test; and new tests whose only assertions check existence (`is not None`, truthiness, `toBeDefined`) or that no error was raised."
  - "Each signal is a count with the file and line it came from, and the same rules apply to every change whoever wrote it. Nothing tries to guess whether a person or a model wrote the code."
  - "In the first version every signal warns and none blocks, in every tier. A tier can opt in to blocking per signal with `slop.block: [<signal>, ...]`; a blocked signal over its limit is refuted in Verify like any other lens finding, so the builder can repair it within `max_repair`."
  - "A signal can be waived per tier in `slop.ignore`, a map from signal to the reason. A waiver without a reason is a validation error, as for SARIF waivers."
  - "A new evidence kind, `mutation`, reads a report in the open mutation-testing-report-schema JSON (written by Stryker, and by converters for PIT and mutmut) and passes when the mutation score on the lines the change touched reaches `min_score` (default 0.6). Mutants outside the changed lines do not count, so an old codebase is not failed for its history. A report with no mutants on the changed lines passes and says so."
  - "Mutation evidence is bound and sourced like other evidence: run on the change's worktree and bound to its tree hash, or read in CI and bound to HEAD; a report the change could have written is refused (NFR-evidence-not-supplied-by-the-change). A missing or unparseable report is a failure, never a pass."
  - "By default the highest risk tier requires a `mutation` source. A team turns that off only with `mutation_waived: <reason>` on the tier, which the run record shows. A highest tier with neither a mutation source nor a waiver is a validation warning in the first release, and the line records mutation evidence for it as `missing` without blocking; in the release after, it becomes an error and missing mutation evidence fails the tier."
  - "The run record and `keelspec evidence` list each signal's count, limit, whether it warned or blocked, and each waiver with its reason, and for mutation evidence the score, killed and surviving counts on changed lines. They hold counts, rule names and file:line locations only, never code snippets (I-8)."
  - "`keelspec runs` reports slop trends over a window: duplicated blocks added per merged change, the share of changed lines that are moved code (refactoring), churn (lines a change rewrote that a commit within 14 days of its base had added, read with git blame), and mutation score on changed lines. Each is read from records the line already keeps; the metrics schema moves to keelspec-metrics/3 and /2 fields stay unchanged."
  - "Verify gains a sixth refuting lens, `slop`, which asks the critic for code that duplicates something the repository already has, error handling that hides a failure, padding (comments or code that restate what is already there, unused parameters, dead branches) and tests that would pass with the behaviour removed. Its verdicts are recorded and counted per lens like the other five, and its tokens are metered like any station's."
  - "`slop` is in the default lens set. A tier that lists its own `lenses` uses exactly that list, so existing configs that list lenses behave as before."
  - "`keelspec validate` reports an unknown signal name in `slop.block` or `slop.ignore`, a waiver with no reason and an invalid `min_lines` or limit (PAC-095), an invalid `min_score` as a malformed evidence source (PAC-091), and (as a warning first, an error the release after) a highest tier with no mutation source or waiver (PAC-096)."
---
**Why.** Agent-written changes fail in recognisable ways: copy-paste instead of reuse,
error handling that hides failures, and tests that reach coverage without checking
anything. GitClear's 2026 data (623 million changes) shows duplicated blocks up 81%
since 2023, moved code down from 21% to 3.8% of changed lines, and 47% more
error-masking constructs. GitClear sells measurement tools, so the figures are a
direction, not a benchmark. Coverage alone does not show a test checks anything;
mutation testing does, by planting small bugs and seeing whether the tests notice.

**What this is not.** It does not detect AI-written code. Open-source maintainers report
that detection does not work reliably, and on the line every change is agent-made
anyway. The signals measure the slop itself, the same way for every author.

**Decisions taken (2026-12-28).** Signals warn first, with blocking opt-in per tier.
Mutation evidence is the default at the highest tier, waivable only with a reason. The
`slop` lens is part of this feature.

**Upgrade path (decided 2026-12-28).** A project that upgrades without declaring a
`mutation` source gets a validation warning, not an error, for the first release, so
its highest-tier changes are not blocked. The release after makes it an error. The
CHANGELOG for the first release says so.

**Already exists.** Required evidence (`delivery.evidence`, `require_evidence`,
`keelspec/gate_evidence.py`), the five Verify lenses, per-tier `lenses`, factory
metrics in `keelspec/metrics.py`, and the `coverage` lens, which already asks whether a
criterion's test would pass with the feature deleted. Mutation evidence makes that
question measurable.

**Shipped (unreleased).** `keelspec/slop.py` (the signals, the `slop-signals` Verify
lens, `keelspec slop`), the `mutation` kind in `keelspec/gate_evidence.py`, the `slop`
critic in `keelspec/orchestration.py`, trends in `keelspec/metrics.py`, and
`tests/test_slop.py`. Built as decided, with these details settled in the build: the
deterministic lens is named `slop-signals` so it does not collide with the `slop`
critic; the CI binding for a mutation report is each reported file's `source`, which
must equal that file at HEAD, because the schema has no commit field; churn is read
with `git blame` at the change's base rather than by matching merged runs. Building it
also found a bug it was meant to find: the first draft copied `tree_hash` from
`gate_evidence.py`, and the signal flagged it.
