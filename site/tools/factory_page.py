"""The /factory page: running a line of features, AI approval of low-risk changes,
the project's checks, merge-check in CI, and how to demo it.

The demo output below comes from examples/factory-demo/run_demo.py, trimmed (paths
shortened, repeated station lines elided). If the demo changes, re-run it and update
the outputs here.
"""
from __future__ import annotations

import html


def code(text: str) -> str:
    return f"<pre><code>{html.escape(text.strip(chr(10)))}</code></pre>"


ROUTE = """
 proposed change  (diff read from git, never from the builder's account of it)
       |
 [code]  tier allows ai_approval? ---------------- no --> a person reviews
 [code]  every critic answered, none refuted? ---- no --> a person reviews
 [code]  every check passed? --------------------- no --> a person reviews
 [code]  no open question? ----------------------- no --> a person reviews
 [code]  no escalation rule hit, under size? ----- no --> a person reviews
       | all yes
 [agent] AI approver (ST-08b), no tools ---------- no --> a person reviews
       | yes
 branch keelspec/<id> + run record
       |
 [CI]    keelspec merge-check  ------------------- fail -> a person reviews
       | pass
 [CI]    auto-merge, through GitHub's merge queue (your token, your rules)
"""

C = [code(t) for t in (
    '''
git clone https://github.com/tarvitave/keelspec
cd keelspec
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\\Scripts\\activate
pip install -e ".[runtime]"
python examples/factory-demo/run_demo.py
''',
    '''
1. Three features are ready. Run them down the line together, each in its own
   worktree, and put each proposal on a branch.
$ keelspec line --status ready --builder claude-code --branch --parallel 1
── [FEAT-card-limits] risk tier: high (score 5)
── [FEAT-card-limits] checks: checks join Verify
── [FEAT-card-limits] Understand ... Develop, Clean, Test, Verify, Report
── [FEAT-card-limits] approval: needs a person -- its risk tier does not allow AI
   approval (high); escalation rule 'payments': money moves here (src/payments/limits.py)
── [FEAT-card-limits] branch keelspec/FEAT-card-limits: the change and its run record
── [FEAT-copy-fix] risk tier: light (score 0)
── [FEAT-copy-fix] approval: AI approver (low risk)
── [FEAT-copy-fix] branch keelspec/FEAT-copy-fix: the change and its run record
── [FEAT-fx-rounding] risk tier: light (score 0)
── [FEAT-fx-rounding] approval: needs a person -- escalation rule 'payments': money
   moves here (src/payments/fx.py)
FEAT-card-limits  proposed (needs review)  branch keelspec/FEAT-card-limits
FEAT-copy-fix     proposed (AI-approved)  branch keelspec/FEAT-copy-fix
FEAT-fx-rounding  proposed (needs review)  branch keelspec/FEAT-fx-rounding

2 proposal(s) waiting for a person.
''',
    '''
3. CI on the AI-approved pull request: merge-check re-derives everything from the
   branch itself.
$ keelspec merge-check --base origin/main
merge-check: FEAT-copy-fix-20261207T122349Z is AI-approved and low risk; the pull
request may merge without a person's review

4. Someone pushes one more commit after approval. A person reviews it now.
$ keelspec merge-check --base origin/main
merge-check: needs a person's review
  - file(s) changed after approval: src/receipts.py
''',
    '''
pip install "keelspec[runtime]"
npm install -g @anthropic-ai/claude-code   # or Codex; or use the built-in builder
export ANTHROPIC_API_KEY=...           # the critics, Triage and the AI approver
''',
    '''
# product.config.yaml
delivery:
  risk_factors:
    customer_impact: {high: 3, medium: 1}
    moves_money: {true: 5}
  tiers:
    - name: high
      min_score: 5
      approvers: [product-owner, payments-ops-lead]
      independent_critic: true
      mutation_waived: "no mutation tool yet"   # or require mutation evidence
    - name: light
      min_score: 0
      ai_approval: true            # the AI approver may sign off, if the review allows
  escalate:                        # on top of dependencies, migrations, infra, CI...
    - name: payments
      paths: ["src/payments/**", "src/ledger/**"]
      reason: money moves here
  max_diff_lines: 300
  review_capacity: 4               # hold new work while 4 proposals wait for a person
  checks:
    fast: ruff check .             # after every edit, straight back to the builder
    full: python -m pytest -q      # a lens: the builder cannot finish while it fails
    e2e: npx playwright test       # a lens; screenshots kept with the run, hashed
    artifacts: ["test-results/**/*.png"]
''',
    '''
keelspec orchestrate FEAT-copy-fix --builder claude-code --branch   # one feature
keelspec line --status ready --builder claude-code --branch          # the backlog
keelspec line                                                        # the ledger
git push origin keelspec/FEAT-copy-fix                               # open the PR
''',
    '''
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
''',
    '''
keelspec ui                          # the Line tab: ledger, routes, reasons, checks
keelspec line --reviewed FEAT-fx-rounding --by "Dana Ops"
keelspec kaizen                      # .keelspec/kaizen.md: what keeps going wrong
''',
    '''
pip install "keelspec[mcp]"          # the MCP server needs the extra
/plugin marketplace add tarvitave/keelspec
/plugin install keelspec@keelspec
''',
)]

BODY = f"""
<span class="eyebrow">The factory</span>
<h1>A backlog down the line, with AI approval for the small stuff</h1>

<p>One feature at a time is fine for a pilot. A team has a backlog, and a review queue
that grows faster than anyone can clear it. This page shows how KeelSpec runs several
features at once and checks each change against your own tests. Low-risk changes can
be signed off by an AI approver; a person still approves everything else. Your CI does
the merging, never KeelSpec.</p>

<p>The rule hasn't changed: <strong>agents propose, gates enforce</strong>. What's new
is that "a person approves" becomes "a person approves, unless the change is provably
small and safe". Code decides what counts as provably small and safe. The agent never
does.</p>

<h2>Who approves a change</h2>
{code(ROUTE)}

<p>Every step marked <code>[code]</code> is deterministic. The AI approver is only asked
once all of them say yes. It reads the diff, the critics' verdicts and the brief, has no
tools, and refuses at any doubt. It can turn down a change that qualifies; it can never
approve one that doesn't. A change that touches money, dependencies, migrations,
infrastructure, agent configuration, credentials or CI always goes to a person,
whatever its tier says. So does anything over the size limit.</p>

<h2>See it in one minute, offline</h2>

<p><strong>Try it in your browser:</strong> the <a href="/playground.html#factory">factory
tab in the playground</a> runs this demo on our server with your settings. Change a
feature's risk, the size limit or the escalation paths, make the approver say no, and see
who approves what, and why.</p>

<p>The repository has the same demo that needs no API key and calls no model. It builds a small
git repository in a temporary directory, with three ready features, and runs the real
code over it: worktrees, the change review, escalation rules, your checks, AI approval,
branches, the ledger, merge-check and kaizen. Only the models are scripted. The builder
is a stand-in for the <code>claude</code> CLI that makes a fixed edit per feature. The
critics and the approver are KeelSpec's offline stub, and the approver says yes when
asked. The point is to show what the deterministic parts decide.</p>
{C[0]}

<p>Three features, three different outcomes:</p>
{C[1]}

<p>The copy fix qualified, so the approver was asked, and its branch carries the change
and the run record. The rounding change sat in a low tier, but it touched
<code>src/payments/</code>, so an escalation rule sent it to a person and the approver
was never asked. The card limit is high risk, so a person was always going to review
it.</p>

<p>Then CI. <code>merge-check</code> doesn't trust the run record. It re-derives every
condition from the pull request: exactly the approved files, with exactly the approved
contents (git blob ids), the change review again, and the feature's tier read from
the product at <code>HEAD</code>.</p>
{C[2]}

<p>The rest of the demo marks the payments change as reviewed, which frees its slot in
the review queue, and writes <code>.keelspec/kaizen.md</code>.</p>

<h2>Use it on your repository</h2>

<h3>1. Install, and pick a builder</h3>
{C[3]}
<p>The builder runs in a throwaway git worktree, never in your working tree. Its own
CLI handles its own login; KeelSpec never touches the credentials. A builder that edits
the spec, the gate or CI has its step rolled back.</p>

<h3>2. Say what is risky</h3>
{C[4]}
<p>Leave <code>ai_approval</code> off for anything that moves money. The checks are your
own commands, run in the builder's worktree; a model never chooses them.</p>

<h3>3. Run the line</h3>
{C[5]}
<p><code>keelspec line</code> runs each feature in its own worktree and keeps
<code>.keelspec/ledger.json</code>. At <code>review_capacity</code> it holds new work
instead of piling up proposals nobody has time to read. AI-approved changes don't
count against that limit.</p>

<h3>4. Let CI decide what merges</h3>
{C[6]}
<p>When merge-check fails, the job prints the reasons and the PR waits for a person,
as it always did. Don't make this job a required check. Turn on GitHub's merge queue
for <code>main</code>. Two changes can each pass alone and break together; the queue
reruns your checks on the combined code before each merge. If your branch protection
requires an approving review, AI-approved PRs wait for one too. Relaxing that for
<code>keelspec/</code> branches is your organisation's decision.</p>

<h3>5. Watch it, review, improve it</h3>
{C[7]}
<p>Kaizen lists the lens that refutes most often, the triage cause that keeps coming
back, the checks that keep failing, the escalation rules that keep firing, and why the
approver declined, each with where to fix it. The file's last section, "Changes we
made", is for you, and regenerating the file keeps it.</p>

<h3>6. In Claude Code</h3>
{C[8]}
<p>The plugin runs <code>keelspec validate</code> after every spec edit and feeds the
findings back to Claude. It also adds the product graph over MCP and two skills:
<code>/keelspec:write-spec</code> and <code>/keelspec:run-line</code>. If your project
builds with <code>-p</code>, set <code>plugin:</code> in <code>product.config.yaml</code>
so the hook and the MCP server load the same plugin.</p>

<h2>What it does not do</h2>
<ul>
<li><strong>It does not merge.</strong> Merging happens in your CI, with your token,
under your branch protection.</li>
<li><strong>It does not replace your merge queue.</strong> Use GitHub's.</li>
<li><strong>It does not host anything.</strong> It runs on your machines and your CI.
The ledger and the run records are files in your repository.</li>
<li><strong>The approver can't vouch for what it didn't read.</strong> It sees the
first 12,000 characters of the diff and refuses if it would need more to decide. The
size limit usually stops such changes before they reach it.</li>
<li><strong>The per-edit check is per step for external builders.</strong> The built-in
builder runs <code>fast</code> after every file it writes. Claude Code and Codex run it
after each step they take.</li>
</ul>

<p>More detail: <a href="https://github.com/tarvitave/keelspec/blob/main/docs/factory.md">docs/factory.md</a>.
To try it live, open the <a href="/playground.html#factory">playground's factory tab</a>.</p>
"""
