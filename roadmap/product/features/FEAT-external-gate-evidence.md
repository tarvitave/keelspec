---
id: FEAT-external-gate-evidence
title: "Required evidence: a risk tier can require results from tools the team already runs"
status: idea
outcome: OUT-agent-changes-pass-risk-review
nfrs: [NFR-evidence-not-supplied-by-the-change]
customer_impact: high
data: internal
reversible: true
acceptance:
  - "`delivery.evidence` in product.config.yaml names evidence sources, each with an id, a kind and a rule for passing. A risk tier lists the source ids it requires in `require_evidence`. A tier without the field requires none, so existing configs behave exactly as before."
  - "The first version has two kinds. `command` runs a command in the change's worktree and passes on exit code 0, like `checks.full`, but under its own name. `sarif` reads a SARIF 2.1.0 file and passes when no result reaches the source's `fail_on` level (`error` by default, or `warning`), optionally ignoring rule ids listed in `ignore_rules`."
  - "Missing evidence is a failure, never a pass. A command that cannot start, a SARIF file that is absent or does not parse, and a source with no result for this change all fail the requirement and say which one."
  - "Evidence is bound to the exact change: a command result to the worktree's tree hash, and a SARIF file to the commit named in its `versionControlProvenance`, which must equal the change's HEAD. A SARIF file without provenance for that commit is refused as unbound."
  - "A SARIF file the change itself adds or modifies is refused, and so is any path inside product_dir, `.keelspec/` or the change's diff. Results come from the CI job or the line, never from the code being judged (NFR-evidence-not-supplied-by-the-change)."
  - "In the line, required evidence runs before Verify. A failure is shown to the builder as `checks.full` output is, so the builder can repair it within `max_repair`. A change cannot reach the human gate or the AI approver while required evidence fails."
  - "A tier with `ai_approval: true` and required evidence lets the AI route through only when every required source passed. `keelspec merge-check` re-reads the evidence in CI and fails when a source the feature's tier requires, read from the product at HEAD, has no passing result for HEAD."
  - "The run record and `keelspec evidence` list each required source by id, kind, result, commit or tree hash, and counts by SARIF level. They hold no finding messages, file paths or code snippets from the tools (I-8)."
  - "`keelspec validate` reports a tier that requires an unknown source id, and a `sarif` source with an invalid `fail_on`, as errors with new codes from the spare core range, PAC-090 to PAC-099."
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

**Out of scope for the first version.** Reading GitHub check runs or commit statuses
(KeelSpec has no GitHub API client today, and a status can be set by anyone with
write access unless the reader also checks which app wrote it), vendor APIs such as a
SonarQube server's quality gate, running the tools for the team, and a dashboard of
results across repositories.

**Open questions.**

1. Should GitHub check runs come next, restricted to named GitHub Apps, or is a SARIF
   file written by the CI job enough for the first audience?
2. Should `ignore_rules` require a reason per rule, recorded in the evidence, so a
   reviewer can see why a finding was waived?
3. Should a SARIF source also be able to fail on a count (for example, more than five
   warnings), or is a level threshold enough?
