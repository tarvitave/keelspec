---
id: FEAT-github-check-evidence
title: "Required evidence from GitHub check runs, accepted only from GitHub Apps the team names"
status: shipped
outcome: OUT-agent-changes-pass-risk-review
nfrs: [NFR-evidence-not-supplied-by-the-change]
customer_impact: high
data: internal
reversible: true
acceptance:
  - "`delivery.evidence` accepts a third kind, `github_check`, with a check run `name` and the numeric `app_id` of the GitHub App that must have written it. Both are required; a `github_check` source without either is reported by PAC-091 (a malformed evidence source). The app is named by id, not by slug, because a slug changes when the app is renamed and an id never does."
  - "A `github_check` source passes only when the latest completed check run with that name, on the change's head commit, was written by that app and has a conclusion in the source's `accept` list. `accept` defaults to `[success]` and may also hold `neutral` and `skipped`; any other value is a PAC-091 error. `neutral` and `skipped` count only when the source lists them. A run with the right name from any other app is ignored, never counted, and the result says that one was seen."
  - "Commit statuses are never read, under any name, because a status does not record which app wrote it."
  - "A source naming the GitHub Actions app (id 15368) is a validation error with a new code, PAC-092, unless it opts in with `trust_actions_app`, which holds the team's reason, such as the organisation ruleset that stops a pull request changing the workflow. An empty reason is the same PAC-092 error. Without the opt-in, the error says that a pull request's own workflow files run with a token that can write check runs as that app, so its check runs are something the change can write itself (NFR-evidence-not-supplied-by-the-change), and suggests the check run of the app that does the scan instead."
  - "A result accepted through `trust_actions_app` says so: the run record, `merge-check --json` and `keelspec evidence` carry the opt-in and its reason with the result, and `merge-check` prints it beside the pass, so a reviewer sees which evidence rests on the team's word about its workflows."
  - "`keelspec merge-check` reads check runs for the pull request's head commit, taken from the `pull_request` event payload when there is one and from `HEAD` otherwise, not for the merge commit that `actions/checkout` makes. The result records the commit it read."
  - "A check run that has not completed is waited for, polling until it completes or the source's `timeout` (default 900 seconds) runs out. No completed run in time, no run at all, a missing token, a refused request, a rate limit and a network error each fail the requirement and say which one. Missing evidence is never a pass."
  - "In the line, a `github_check` source is recorded as `pending`, never as passed, because a change that has not been pushed has no check runs. An AI-approved change still merges only when `merge-check` finds it passing."
  - "The API client uses the Python standard library, so this adds no dependency. It reads the repository from `GITHUB_REPOSITORY`, the API address from `GITHUB_API_URL` (so GitHub Enterprise Server works), and the token from the environment variable the source names in `token_env` (default `GITHUB_TOKEN`), which needs only `checks: read`. The token never appears in output, logs or records."
  - "The run record, `merge-check --json` and `keelspec evidence` hold the source id, kind, result, commit, check run id, app id and slug, and conclusion. They hold none of the check run's output title, summary, text or annotations (I-8)."
  - "Tests run against a local fake of the check runs endpoint. They cover a pass, each refused conclusion, a same-name run from another app, a re-run where the latest completed run decides, pagination past 100 runs, an in-progress run that completes and one that times out, and each failure to reach the API."
---
**The gap.** Many scanners report to a pull request as a GitHub check run rather than
as a file: CodeQL and other code scanning tools, Snyk, SonarCloud, Semgrep's app.
Required evidence can only read a SARIF file an earlier CI step wrote, so a team whose
scanner reports only as a check run has to write a CI step that downloads the result
again. Branch protection can require a check by name, but for every pull request
alike, and with no record kept with the feature.

**Why the app, not the name.** Anyone with write access can create a check run or a
commit status with any name. What GitHub does vouch for is the app that wrote a check
run: only an installed app with permission to write checks can write one as itself.
So the app is what turns a check run into evidence, and the source must name it.

**Why the GitHub Actions app needs an opt-in.** A workflow job's check runs are
written as the GitHub Actions app, and so are any check runs a workflow writes with
its token. A pull request that changes `.github/workflows/` runs its own version of
those workflows, so the change could post a passing check run under any name. The
scanner's own app is not exposed in the same way: the change cannot make it write a
result it did not find. Some teams do close that door, for example with workflows an
organisation ruleset requires and a pull request cannot edit. KeelSpec cannot see
that from the repository, so it takes the team's word, asks for the reason in
writing, and shows it with every result that relies on it.

**What it can claim.** That an app the team trusts reported this result on this
commit. Not that the app's configuration is right: whoever installed the app decides
what it checks, and the record names the app so a reviewer can see which one it was.

**Out of scope.** Commit statuses (above), reading annotations or SARIF back from the
code scanning API, vendor APIs such as a SonarQube server's quality gate, and Git
hosts other than GitHub.

**Decided (2026-12-24).**

1. The GitHub Actions app is allowed behind an explicit opt-in, `trust_actions_app`,
   which needs a reason and is shown with every result that uses it.
2. `merge-check` waits for a check run still in progress, up to the source's
   `timeout`, 900 seconds by default.
3. `neutral` may be listed in `accept`. It counts only when the source lists it.
