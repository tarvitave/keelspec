# Running a line: batches, change review, AI approval, checks and kaizen

`keelspec orchestrate` builds one feature and stops with a report. This page covers
what a team needs once there is a backlog: several features at once, a ledger, the
project's own checks inside the loop, a change review that reads the diff, approval
by an agent for low-risk work, a merge path through CI, and a log of what the line
keeps getting wrong.

To see it without an API key: `python examples/factory-demo/run_demo.py`. It runs
three features through the real code with scripted models, in under a minute. The
same demo runs in the browser, with your settings, in the
[playground's factory tab](https://keelspec.com/playground.html#factory). The
walkthrough is at [keelspec.com/factory.html](https://keelspec.com/factory.html).

## The rule this page changes, and the one it keeps

Before 1.1, every proposed change waited for a person. That is still the default,
and still the right answer for a change to how money moves. A risk tier can now say
`ai_approval: true`. A change at that tier can be signed off by the AI approver
instead of a person, but only when the deterministic change review finds it low
risk. The agent can refuse a change that qualifies; it can never approve one that
does not.

What does not change: **the gate is never an agent, and KeelSpec merges nothing.**
An AI-approved change is a branch and a run record. Your CI decides whether it
merges, with your repository's token, under your branch protection.

## Change review

After the line proposes a change, KeelSpec reads the diff from git (never from the
builder's account of it) and checks it against escalation rules. A rule hit sends
the change to a person whatever its tier says.

Built-in rules, on unless `escalate_defaults: false`:

| rule | paths |
|---|---|
| dependencies | `package.json`, lockfiles, `requirements*.txt`, `pyproject.toml`, `go.mod`, `Cargo.toml`, `pom.xml`, `Gemfile`... |
| migrations | `**/migrations/**`, `**/alembic/**`, `*.sql` |
| infrastructure | `Dockerfile`, compose files, `*.tf`, `**/k8s/**`, `**/helm/**` |
| agent-configuration | `.claude/**`, `CLAUDE.md`, `AGENTS.md`, `.cursor/**`, `.mcp.json` |
| credentials | `.env*`, `*.pem`, `*.key` |
| ci | `.github/**` and the other CI configurations |

Add your own, and set the size limit:

```yaml
delivery:
  escalate:
    - name: payments
      paths: ["src/payments/**", "src/ledger/**"]
      reason: money moves here
    - name: auth
      paths: ["src/auth/**"]
  max_diff_lines: 300          # added + removed; above this, a person reviews
```

`*` stays within a directory and `**` crosses them. A pattern with no slash matches
the file name anywhere, so `package.json` matches `web/package.json`.

## AI approval

```yaml
delivery:
  tiers:
    - name: high
      min_score: 5
      approvers: [product-owner, security]
      mutation_waived: "no mutation tool yet"   # see "Slop signals" below (PAC-096)
    - name: light
      min_score: 0
      ai_approval: true
```

A proposed change goes to the AI approver (station ST-08b) only if all of these
hold. Each is checked in code:

1. Its tier has `ai_approval: true`.
2. The line proposed it. Nothing was refuted, blocked or routed to a person.
3. No Disambiguate question was left open, even on an advisory gate.
4. There is a measured change: a diff read from git. That means an external
   builder, the built-in builder with `--isolate`, or `keelspec line`.
5. Every critic answered (no abstentions), and none refuted, not even with a minor
   finding.
6. Every configured check passed. The checks are lenses, so this is the same as 5.
7. No escalation rule hit, no protected path was touched, and the diff is under
   `max_diff_lines`.

The approver reads the diff, the verdicts and the brief. It has no tools and is
told to refuse at any doubt. Anything other than a clear, well-formed yes counts as
a no. That includes a timeout, an error, or a malformed answer.

The run record says what happened:

```json
"approval": {
  "route": "ai",
  "reasons": [],
  "approver": {"station": "ST-08b", "model": "claude-opus-5", "approve": true,
               "reasoning": "...", "concerns": []}
}
```

For a person, `route` is `"human"` and `reasons` lists every condition that failed.

## From approval to merge

```bash
keelspec orchestrate FEAT-copy-fix --builder claude-code --branch
git push origin keelspec/FEAT-copy-fix
```

`--branch` commits the change and its run record to `keelspec/<id>`. It uses
`commit-tree`, so there is no checkout and no hooks, and your working tree is
untouched. The commit carries the `KeelSpec-Run:` trailer.

In CI, `keelspec merge-check` decides whether the pull request may merge without a
person's review. It does not trust the record. It re-derives everything from the
repository:

- The run named by the trailer was AI-approved.
- The PR changes exactly the approved files, with exactly the approved contents
  (git blob ids). A commit pushed after approval sends it back to a person.
- The diff still passes the change review, and touches no protected path.
- The feature's tier, read from the product at `HEAD`, still allows AI approval.
- Every source of [required evidence](#required-evidence) that tier names passes,
  judged again on the pull request's own checkout.

```yaml
# .github/workflows/keelspec-merge.yml
on: pull_request
permissions: { contents: write, pull-requests: write }
jobs:
  merge-check:
    if: startsWith(github.head_ref, 'keelspec/')
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with: { fetch-depth: 0 }
      - run: pip install keelspec
      - run: keelspec merge-check --base origin/${{ github.base_ref }}
      - run: gh pr merge --auto --squash "${{ github.event.pull_request.number }}"
        env: { GH_TOKEN: "${{ secrets.GITHUB_TOKEN }}" }
```

When merge-check exits 1, the job fails with the reasons and the PR waits for a
person, as it always did. Don't make this job a required check, or a red result
would block the person's merge too. Your branch protection decides what auto-merge
waits for. If it requires an approving review, AI-approved PRs wait for one as well.
Relaxing that requirement for `keelspec/` branches is your organisation's decision,
not KeelSpec's.

**Use GitHub's merge queue.** Two changes can each pass alone and break together.
A merge queue re-runs your required checks on the combined code before each merge,
one at a time. KeelSpec does not build its own queue. Turn on "Require merge queue"
in the branch protection for `main`.

## The project's checks

```yaml
delivery:
  checks:
    fast: ruff check . && python -m pytest -q -x tests/unit
    full: python -m pytest -q
    e2e: npx playwright test
    artifacts: ["test-results/**/*.png", "playwright-report/**"]
    timeout: 900
```

- `fast` runs after every file the built-in builder writes, with its output in the
  same tool result, and after every step an external builder takes. A broken import
  is fixed in the next turn.
- `full` joins Verify as the `checks` lens. If it fails, the change is refuted and
  goes back through triage and repair. The builder cannot finish while its checks
  fail, whatever it says about them.
- `e2e` joins Verify as the `e2e` lens. Files matching `artifacts` are copied to
  `.keelspec/runs/<feature>-<stamp>-evidence/`, and each one's path, size and
  sha256 are recorded on the run.

Checks run in the builder's worktree, or in your tree when the built-in builder
writes there with `--write`. They are your commands, from your repository; a model
never chooses them.

## Required evidence

`checks` apply to every tier. Required evidence is for the results a tier needs on
top: a clean security scan for a high-risk change, say. Each source has an id, and a
tier lists the ids it requires.

```yaml
delivery:
  evidence:
    - id: semgrep
      kind: sarif
      command: semgrep scan --sarif --output semgrep.sarif   # optional: see below
      path: semgrep.sarif
      fail_on: error            # error (default), warning, or none for counts only
      max_results: {warning: 5} # optional: at most this many at a level
      ignore_rules:             # optional: every waiver needs a reason
        python.lang.security.audit.eval: "tests only; the code never ships"
    - id: licences
      kind: command
      command: python scripts/check_licences.py
  tiers:
    - name: high
      min_score: 5
      require_evidence: [semgrep, licences]
```

- **`command`** runs where the change lives and passes on exit code 0.
- **`sarif`** reads a SARIF 2.1.0 file, the format most code scanners write. Results
  whose `kind` is not `fail` don't count, and a result with no level counts as a
  warning, as SARIF says. Suppressions written inside the SARIF are ignored, because
  an in-code `nosemgrep` comment is part of the change. Only the team's
  `ignore_rules` waive a rule, and the record lists each one with its reason and how
  many results it waived.

**Where it runs.** In the line, required evidence joins Verify as the `evidence`
lens. A failure is refuted and goes back through repair like a failing `checks.full`,
so the change can't reach the gate while it fails. A `sarif` source with a `command`
is run by the line. Without one, it's read in CI. The line records it as `pending`,
and `keelspec merge-check` reads the file an earlier CI step wrote:

```yaml
      - run: semgrep scan --sarif --output semgrep.sarif   # path: semgrep.sarif
      - run: keelspec merge-check --base origin/${{ github.base_ref }}
```

**GitHub check runs.** A scanner that reports to the pull request as a check run
(CodeQL and other code scanning, Snyk, SonarCloud, Semgrep's app) is a
`github_check` source. Name the check run and the numeric id of the GitHub App that
writes it. Find the id in the check run's `app.id` from
`gh api repos/OWNER/REPO/commits/SHA/check-runs`; an id never changes, a slug does
when the app is renamed.

```yaml
    - id: codeql
      kind: github_check
      name: "CodeQL"            # the check run's name
      app_id: 57789             # the app that must have written it (look yours up)
      accept: [success]         # the default; neutral and skipped may be added
      timeout: 900              # seconds to wait for a run still in progress
      token_env: GITHUB_TOKEN   # the default; it needs only checks: read
```

`keelspec merge-check` reads the check runs on the pull request's head commit (from
the `pull_request` event, not the merge commit `actions/checkout` makes), and waits
for one that hasn't appeared or completed, up to `timeout`. The latest completed run
from that app decides. A run with the same name from any other app is ignored, and
the result says one was seen: anyone with write access can create a check run under
any name, but only an installed app can write one as itself. Commit statuses are
never read, because a status doesn't record who wrote it. No run in time, a missing
token, a refused request, a rate limit or a network error each fail the requirement.
In the line the source is `pending`: an unpushed change has no check runs.

Give the job `checks: read`, and the API address comes from `GITHUB_API_URL`, so
GitHub Enterprise Server works too:

```yaml
    permissions: {contents: read, checks: read}
    steps:
      - run: keelspec merge-check --base origin/${{ github.base_ref }}
        env: {GITHUB_TOKEN: "${{ github.token }}"}
```

**The GitHub Actions app needs your reason.** A workflow job's check runs are
written as the GitHub Actions app (id 15368), and a pull request that edits
`.github/workflows/` runs its own version of those workflows, with a token that can
write check runs as that app. So `validate` reports a source naming that app as
PAC-092, unless `trust_actions_app` gives the reason a pull request can't change
those workflows, such as an organisation ruleset that requires them. Every result
accepted that way carries the reason, in the run record, `merge-check --json` and
`keelspec evidence`, and `merge-check` prints it beside the pass.

**The change can't supply its own evidence.** In the line, a file already at `path`
before the scanner runs is refused: the builder may have left it. The line deletes
the file after reading it, so it never joins the diff. In CI, a SARIF file that is
committed in git, or that sits under the product directory or `.keelspec/`, is
refused. Every run in it must name `HEAD` in `versionControlProvenance`, so a result
for another commit doesn't count. Missing evidence fails: no file, a file that
doesn't parse, a command that can't start.

**Protect what the evidence depends on.** A `command` runs your repository's code,
and most scanners read their rules from the repository. A change that edits the
scanner's script or its rules could weaken the scan it is judged by. Add those paths
to `delivery.escalate`, so a change to them always goes to a person:

```yaml
  escalate:
    - name: evidence
      paths: [".semgrep.yml", "scripts/check_licences.py"]
      reason: the scan a change is judged by
```

**What is recorded.** The run record, `keelspec merge-check --json` and
`keelspec evidence` list each source by id, kind and result, what it was bound to (a
tree hash for anything run on the change, the commit for a SARIF file read in CI),
counts by level, the rule ids that counted and the waivers. No finding message, file
path or code snippet from a tool is recorded. Nothing here replaces your repository's
required status checks: branch protection applies one set of checks to every pull
request, and this adds checks that depend on the feature's risk and are kept with its
record. For a check run the record holds its id, the app's id and slug and the
conclusion, never its output title, summary, text or annotations. `validate` reports
a tier that requires an undeclared source (PAC-090), a malformed source (PAC-091) and
an untrusted GitHub Actions source (PAC-092).

## Slop signals

Agent-written changes fail in recognisable ways: copy-paste instead of reuse, error
handling that hides a failure, and tests that reach coverage without checking
anything. The line counts those in every change, from the diff, with no model, and
applies the same rules to every change whoever wrote it. It does not try to guess
whether a person or a model wrote the code.

| Signal | What counts |
|---|---|
| `duplicate_blocks` | a run of at least `min_lines` (default 6) normalised lines the change adds that already exists elsewhere in the repository, or that it adds twice. Blank lines, comments, imports and bare punctuation don't count, so a licence header isn't duplication |
| `error_masking` | a catch-all the change adds whose body only passes, logs, continues or returns a default: Python `except:` or `except Exception`, `contextlib.suppress(Exception)`; an empty or log-only `catch` in JavaScript and TypeScript, and `.catch(() => {})` |
| `stubs` | `raise NotImplementedError`, a "not implemented" throw, a `TODO` or `FIXME` comment, and a Python function whose body is only `pass` or `...` (abstract methods and overloads excepted) |
| `tests_deleted` | a test function the change removes and doesn't add back under the same name |
| `assertions_weakened` | in a test file that existed before, assertions removed and not replaced by ones at least as strong |
| `hollow_tests` | a new test that asserts nothing, or whose only assertions check existence (`is not None`, bare truthiness, `toBeDefined`) or that no error was raised. A test that calls a helper named like `check_*` or `assert_*` is given the benefit of the doubt |

**They warn first.** In Verify they join as the `slop-signals` lens. Every signal warns,
in every tier, and the warning is on the run record and in its notes. A tier can opt
in to blocking per signal. A blocked signal over its limit is refuted like any lens
finding, so the builder repairs it within `max_repair`:

```yaml
delivery:
  slop:
    min_lines: 6                      # the shortest duplicated block that counts
    limits: {stubs: 2}                # the count a signal may reach; absent, 0
  tiers:
    - name: high
      min_score: 5
      slop:
        block: [hollow_tests, tests_deleted, error_masking]
        ignore:                       # every waiver needs a reason
          duplicate_blocks: "generated clients are copied on purpose"
```

`keelspec slop` prints the same signals for the working tree, or for a branch in CI
with `--base origin/main`. It exits 1 only when `--feature` names a feature whose
tier blocks a signal that is over its limit.

**Mutation testing.** Coverage shows a line ran, not that a test would notice if it
were wrong. A `mutation` evidence source reads a report in the open
[mutation-testing-report-schema](https://github.com/stryker-mutator/mutation-testing-elements)
JSON (Stryker writes it; PIT and mutmut have converters) and passes when the score on
the lines the change touched reaches `min_score`:

```yaml
  evidence:
    - id: mutation
      kind: mutation
      command: npx stryker run --incremental   # optional: without it, read in CI
      path: reports/mutation/mutation.json
      min_score: 0.6                            # the default
```

Only mutants on changed lines count, so an old codebase isn't failed for its history,
and a report with no mutants there passes and says so. Killed and timed-out mutants
are caught; survived and uncovered ones are missed; compile errors and ignored ones
don't count. It is sourced like SARIF: with a `command` the line produces it after the
change exists and refuses a file that was already there. Without one, `merge-check`
reads it in CI, from a file git doesn't track. The schema has no commit field, so
every file in the report with mutants on changed lines must carry `source` equal to
that file at `HEAD`; a report for an older commit is refused as unbound.

**The highest tier requires it by default.** The tier with the highest `min_score`
must list a `mutation` source in `require_evidence`, or say why not:

```yaml
    - name: high
      min_score: 5
      mutation_waived: "no test suite for the scripts this tier covers yet"
```

The run record shows the waiver and its reason. **A highest tier with neither is an
error (PAC-096)**: `keelspec validate` fails, and `orchestrate` and `line` refuse to
run a feature at that tier until the config is fixed. (In 1.9 this was a warning.) A
tier that requires a mutation source whose report is missing or below its threshold
fails through required evidence, as any other source does.

**Trends.** `keelspec runs` reports, over the last 30 days of runs (`--days`):
duplicated blocks added per change, the share of changed lines that are moved code (a
sign of refactoring), churn (the share of removed lines that a commit within 14 days
of the change's base had added, read with `git blame`) and the mean mutation score on
changed lines. They are measured over merged runs when any merged, otherwise over
proposed runs, and the summary says which. The metrics schema is
`keelspec-metrics/3`; every `/2` field is unchanged.

**The `slop` critic.** Verify has a sixth refuting lens, `slop`. It asks the critic for
what a count can't judge: code that duplicates something the repository already has
under another shape, error handling that hides a failure, padding (comments or code
that restate what's there, unused parameters, dead branches) and tests that would pass
with the behaviour removed. It is in the default lens set. A tier that lists its own
`lenses` runs exactly that list.

**What is recorded.** Each signal's count, limit and action (`warn`, `block` or
`waived`, with the reason), and the `file:line` of each hit, never code. `keelspec
evidence` lists the counts per feature. `validate` reports an unknown signal, a
waiver with no reason, or an invalid `min_lines` or limit (PAC-095), a malformed
mutation source (PAC-091), and a highest tier without mutation evidence (PAC-096).

## What the line reads before it asks

```yaml
delivery:
  context:
    files: [links.code, links.spec]   # fields holding paths, in your vocabulary
    records: [governed_by]            # fields holding ids of artifacts to include
    budget: 24000                     # characters across everything read
    file_budget: 8000                 # characters from any one file or record
```

Without this, Understand and Disambiguate read the graph and nothing else. A
feature that is already being built then gets asked what its own code says, and
the gate blocks on questions a person answers by opening a file.

With it, both stations read the files and records the feature names. Disambiguate
gets them first-hand, not through Understand's summary. A question the code or a
cited record settles is not asked: it is recorded as **assumed**, with the file it
came from, in the run and in the gate file, and handed to Design. If an assumption
is wrong, fix the code or answer it as a question on the next run.

Each question that stays open has a **severity**. `blocking` stops the line;
`advisory` names a default and is recorded without blocking. A question with no
severity blocks. Each also has a **source**, `spec` or `code`, and the gate says
how many came from each:

```
Human gate: 4 open question(s): 3 from the spec alone, 1 raised by the code.
9 settled by what the artifact names (assumed, listed in the gate file).
```

Most questions coming from the spec alone, on a feature with code behind it, means
the spec is thin. If nothing was read at all, the gate says to declare `context`.

The field names are yours; KeelSpec knows none of them. A dotted name reaches into
a mapping. Paths resolve against the repository and then `product_dir`, never
outside the repository. A record is found by id, by file name, or for a number by
the first number in its file name, so `governed_by: [16]` finds
`0016-demo-pages-are-not-indexed.md`. Records are read before files. What does not
fit the budget is cut with a marker or listed as not read, and the run records
each path and its size, never the text.

## Several features: `keelspec line`

```bash
keelspec line FEAT-a FEAT-b FEAT-c --builder claude-code --branch
keelspec line --status ready --parallel 3
keelspec line                         # the ledger
keelspec line --reviewed FEAT-b --by "Dana Ops"
```

Each feature runs in its own git worktree, so two builders never edit the same
files. `.keelspec/ledger.json` records each one: queued, running, held, blocked,
proposed (AI-approved or waiting for review), refuted, needs-human, error or
reviewed. Only the supervisor writes the ledger.

**Pace to review capacity.** `delivery.review_capacity: 4` holds new work while
four proposals are waiting for a person or still running. A line that proposes
faster than people can review builds a queue, and reviews get worse as it grows.
AI-approved changes do not count, because nobody has to review them. Mark a
proposal reviewed when a person has dealt with it; that frees the slot.

The Line tab in `keelspec ui` shows the ledger and every run's approval route,
change size, escalations and checks.

## Kaizen

```bash
keelspec kaizen
```

`keelspec kaizen` writes `.keelspec/kaizen.md`. It lists the lens that refutes
most, the triage cause that recurs, the checks that keep failing, the escalation
rules that keep firing, and why the approver declined. Each comes with where to
make the change: a station's brief, a tier, a check, or the spec template. Below
that is a `## Changes we made` section for people. Regenerating the file keeps it
as you left it, so each change sits next to the evidence that prompted it.

## The Claude Code plugin

`packaging/claude-code-plugin` adds three things to Claude Code:

- a hook that runs `keelspec validate` after every spec edit and feeds the findings
  back;
- the `keelspec mcp` server;
- two skills, `/keelspec:write-spec` and `/keelspec:run-line`.

```
pip install 'keelspec[mcp]'          # the MCP server needs the extra
/plugin marketplace add tarvitave/keelspec
/plugin install keelspec@keelspec
```

If the project builds with `-p`, set `plugin:` in `product.config.yaml` so the hook
and the MCP server load the same plugin.
