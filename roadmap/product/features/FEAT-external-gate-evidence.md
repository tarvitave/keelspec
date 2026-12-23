---
id: FEAT-external-gate-evidence
title: "Required evidence: a risk tier can require results from tools the team already runs"
status: shipped
outcome: OUT-agent-changes-pass-risk-review
nfrs: [NFR-evidence-not-supplied-by-the-change]
customer_impact: high
data: internal
reversible: true
acceptance:
  - "`delivery.evidence` in product.config.yaml names evidence sources, each with an id, a kind and a rule for passing. A risk tier lists the source ids it requires in `require_evidence`. A tier without the field requires none, so existing configs behave exactly as before."
  - "The first version has two kinds. `command` runs a command in the change's worktree and passes on exit code 0, like `checks.full`, but under its own name. `sarif` reads a SARIF 2.1.0 file and fails when any result reaches the source's `fail_on` level (`error` by default, `warning`, or `none` to use counts only), or when the number of results at a level exceeds its limit in `max_results`, such as `{warning: 5}`."
  - "A `sarif` source can waive rules in `ignore_rules`, a map from rule id to the reason it is waived. A waiver without a reason is a validation error. Waived results count toward neither `fail_on` nor `max_results`."
  - "Missing evidence is a failure, never a pass. A command that cannot start, a SARIF file that is absent or does not parse, and a source with no result for this change all fail the requirement and say which one."
  - "Evidence is bound to the exact change: anything run on the change (a command, or a scanner the line runs to write SARIF) to the worktree's tree hash, and a SARIF file read in CI to the commit named in its `versionControlProvenance`, which must equal HEAD. A SARIF file read in CI without provenance for HEAD is refused as unbound."
  - "A SARIF file the change could have written is refused: in the line, one already at the path before the line's scanner runs; in CI, one committed in git; anywhere, one inside product_dir or `.keelspec/`. In-file SARIF suppressions are ignored. Results come from the CI job or the line, never from the code being judged (NFR-evidence-not-supplied-by-the-change)."
  - "In the line, required evidence joins Verify as the `evidence` lens. A failure is refuted, with the source, the reason and the rule ids that counted, so the builder can repair it within `max_repair`. A change cannot reach the human gate or the AI approver while required evidence fails. A SARIF source with no command is read only in CI, and the line records it as `pending`, never as passed."
  - "A tier with `ai_approval: true` and required evidence lets the AI route through only when no required source failed in the line, and an AI-approved change merges only when every required source passes in CI: `keelspec merge-check` re-reads the evidence in CI and fails when a source the feature's tier requires, read from the product at HEAD, has no passing result for HEAD."
  - "The run record and `keelspec evidence` list each required source by id, kind, result, commit or tree hash, counts by SARIF level, and each waived rule id with its reason and how many results it waived. The reasons are the team's own config text. The records hold no finding messages, file paths or code snippets from the tools (I-8)."
  - "`keelspec validate` reports a tier that requires an unknown source id, a `sarif` source with an invalid `fail_on` or `max_results`, and a waiver with no reason, as errors with new codes from the spare core range, PAC-090 to PAC-099."
  - "Nothing here replaces the repository's own required status checks. The docs say so: branch protection applies one set of checks to every pull request, and this adds checks that depend on the feature's risk and are kept with its record."
---
**The gap.** Teams in payments already run SonarQube, Checkmarx, CodeQL, Semgrep and
the like. Today KeelSpec can run one of them only as part of `checks.full`, which is a
single command for every tier, leaves no record of which tool passed, and says nothing
to `merge-check`. A team cannot say "a high-risk change also needs a clean security
scan" and have the line, the approval route and the audit record all agree.

**Why SARIF first.** It is the format most code scanners can already write, it is a
published standard (OASIS SARIF 2.1.0), and it is plain JSON, so it needs no new
dependency and no vendor API. A tool that cannot write SARIF can still be a `command`
source.

**What it can claim.** That the named tools ran on this exact change and met the
rule the team wrote. Not that the change is secure: the evidence is only as good as
the tools and their configuration, and the record says which ones they were.

**Next, after the first version: GitHub check runs.** A `github_check` source reads
check runs on the change's HEAD commit and accepts one only when it was written by a
GitHub App the source names. Anyone with write access can set a commit status or a
check run under any name, so the name alone proves nothing; the app is what makes
it evidence. Commit statuses are never accepted, because they do not record which
app wrote them. This needs a GitHub API client, which KeelSpec does not have today,
so it is its own piece of work: FEAT-github-check-evidence.

**Out of scope for the first version.** GitHub check runs (above), vendor APIs such as
a SonarQube server's quality gate, running the tools for the team, and a dashboard of
results across repositories.

**Decided (2026-12-23).**

1. GitHub check runs come next, restricted to named GitHub Apps.
2. Every waived rule needs a reason, and the evidence records it.
3. A SARIF source can fail on counts per level as well as on a level.
