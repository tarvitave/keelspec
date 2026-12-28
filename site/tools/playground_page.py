"""The /playground page: the payments example, editable and runnable on the site.

The page is static; site/public/playground.js talks to /api/play/*, which the site
API forwards to the playground container (site/playground/). See docs/playground.md.
"""
from __future__ import annotations

import hashlib
import pathlib

JS = pathlib.Path(__file__).resolve().parent.parent / "public" / "playground.js"


def js_version() -> str:
    return hashlib.sha256(JS.read_bytes()).hexdigest()[:10] if JS.exists() else "0"


CSS = """
<style>
.pg-hero { padding-block: clamp(3rem, 6vw, 4.5rem) 1.5rem; }
.pg-hero h1 { font-family: var(--display); font-size: clamp(2.4rem, 5vw, 3.6rem);
  line-height: 1.08; margin: .6rem 0 1rem; }
.pg-hero .lede { max-width: 44rem; font-size: 1.15rem; }
.pg-steps { display: flex; flex-wrap: wrap; gap: .6rem; margin-top: 1.4rem; padding: 0;
  list-style: none; }
.pg-steps li { border: var(--bd-thin); border-radius: 999px; padding: .3rem .9rem;
  background: var(--paper); box-shadow: var(--sh-xs); font-weight: 600; font-size: .92rem; }
.pg-steps li b { color: var(--muted); margin-right: .35rem; }
.pg-panel { border: var(--bd); border-radius: var(--r); background: var(--paper);
  box-shadow: var(--sh); padding: clamp(1rem, 2.4vw, 1.6rem); margin-bottom: 2rem; }
.pg-panel h2 { font-family: var(--display); font-size: 1.45rem;
  margin: 0 0 .3rem; }
.pg-panel > p.pg-intro { color: var(--muted); margin: 0 0 1rem; max-width: 52rem; }
.pg-grid { display: grid; grid-template-columns: 16rem 1fr; gap: 1.2rem; }
@media (max-width: 860px) { .pg-grid { grid-template-columns: 1fr; } }
.pg-files { list-style: none; margin: 0; padding: 0; max-height: 31rem; overflow: auto;
  border: var(--bd-thin); border-radius: var(--r-sm); }
.pg-files li { margin: 0; }
.pg-group { font-family: var(--mono); font-size: .75rem; text-transform: uppercase;
  letter-spacing: .06em; color: var(--muted); padding: .55rem .7rem .2rem; }
.pg-file { display: block; width: 100%; text-align: left; border: 0; background: none;
  padding: .3rem .7rem; font: 500 .85rem var(--mono); cursor: pointer; color: var(--ink);
  overflow-wrap: anywhere; }
.pg-file:hover { background: var(--cream); }
.pg-file.on { background: var(--yellow); }
.pg-file.ro { color: var(--muted); }
.pg-lock { font-size: .7rem; }
.pg-path { font: 600 .85rem var(--mono); margin: 0 0 .4rem; overflow-wrap: anywhere; }
#pg-editor { width: 100%; min-height: 26rem; font: .84rem/1.5 var(--mono); padding: .8rem;
  border: var(--bd-thin); border-radius: var(--r-sm); resize: vertical; background: #fffdf5;
  color: var(--ink); box-sizing: border-box; }
#pg-editor[readonly] { background: #f3f3f3; color: #444; }
.pg-buttons { display: flex; flex-wrap: wrap; gap: .6rem; margin-top: .8rem; }
.pg-buttons .btn { padding: .5rem 1rem; font-size: .92rem; }
.btn.busy { opacity: .6; cursor: progress; }
.pg-note { margin: .8rem 0 0; padding: .55rem .8rem; border-radius: var(--r-sm);
  border: 2px solid var(--grid); background: #fafafa; }
.pg-note.ok { border-color: var(--green); background: #eafaf3; }
.pg-note.bad { border-color: var(--red); background: #fdecef; }
.pg-note.warn { border-color: var(--yellow); background: var(--cream); }
.pg-findings { list-style: none; padding: 0; margin: .6rem 0 0; }
.pg-findings li { padding: .4rem .2rem; border-bottom: 1px solid var(--grid); }
.pg-findings code { font-weight: 700; }
.pg-findings li.error code { color: var(--red); }
.pg-findings li.pass code { color: var(--green); }
.pg-where { color: var(--muted); font-family: var(--mono); font-size: .8rem; }
.pg-sub { color: var(--muted); font-size: .86rem; margin: .25rem 0 0; }
.pg-sub.bad { color: var(--red); }
.pg-flow { display: grid; gap: .5rem; }
.pg-step { display: grid; grid-template-columns: 6.2rem 1fr; gap: .8rem; align-items: start;
  border: var(--bd-thin); border-radius: var(--r-sm); padding: .55rem .7rem;
  background: var(--paper); }
.pg-step.walked { background: #eafaf3; border-color: var(--green); }
.pg-step.current { background: var(--cream); border-color: var(--yellow); box-shadow: var(--sh-sm); }
.pg-step.money { border-left: 8px solid var(--red); }
.pg-kind { display: inline-block; font: 700 .72rem var(--mono); text-transform: uppercase;
  letter-spacing: .05em; padding: .15rem .45rem; border-radius: 6px; border: 1px solid rgba(25,25,25,.15);
  text-align: center; background: #fff; }
.k-agent .pg-kind { background: var(--purple); }
.k-decision .pg-kind { background: var(--blue); color: #fff; }
.k-rule .pg-kind { background: #ddd; }
.k-tool .pg-kind { background: var(--yellow); }
.k-human .pg-kind { background: var(--green); color: #fff; }
.k-handoff .pg-kind { background: var(--orange); }
.k-end .pg-kind { background: var(--ink); color: #fff; }
.pg-step-main strong { font-family: var(--mono); margin-right: .6rem; }
.pg-detail { color: var(--muted); font-size: .88rem; }
.pg-money { display: block; color: var(--red); font-weight: 700; font-size: .82rem; }
.pg-routes { display: flex; flex-wrap: wrap; gap: .3rem .9rem; margin-top: .2rem;
  font-family: var(--mono); font-size: .78rem; }
.pg-route-label { font-family: var(--mono); font-size: .75rem; background: var(--grid);
  border-radius: 4px; padding: 0 .3rem; margin-left: .3rem; }
.pg-legend { display: flex; flex-wrap: wrap; gap: 1rem; font-size: .82rem; color: var(--muted);
  margin: 0 0 .8rem; }
.pg-legend span::before { content: ""; display: inline-block; width: .8rem; height: .8rem;
  border-radius: 3px; margin-right: .35rem; vertical-align: -1px; border: 1px solid rgba(25,25,25,.15); }
.pg-legend .l-walked::before { background: #eafaf3; border-color: var(--green); }
.pg-legend .l-current::before { background: var(--cream); }
.pg-legend .l-money::before { background: var(--red); border-color: var(--red); }
.pg-run-row { display: flex; flex-wrap: wrap; gap: .8rem; align-items: center; }
.pg-run-row select { font: 1rem var(--body); padding: .5rem; border: var(--bd-thin);
  border-radius: var(--r-sm); max-width: 100%; }
.pg-run-head { margin: 1rem 0 .4rem; }
.pg-approval { border: var(--bd); border-radius: var(--r); background: var(--cream);
  box-shadow: var(--sh-sm); padding: 1rem 1.1rem; margin: .8rem 0; }
.pg-approval p { margin: 0 0 .4rem; }
.pg-run-steps { padding-left: 1.4rem; margin: .6rem 0; }
.pg-run-steps li { padding: .35rem 0; border-bottom: 1px solid var(--grid); }
.pg-run-steps li .pg-kind { margin-right: .5rem; font-size: .65rem; }
.pg-run-steps li strong { font-family: var(--mono); }
.pg-agent { margin: .4rem 0 .2rem; }
.pg-agent summary { cursor: pointer; font-size: .88rem; }
.pg-table { width: 100%; border-collapse: collapse; margin-top: .5rem; font-size: .85rem; }
.pg-table th, .pg-table td { text-align: left; padding: .35rem .5rem;
  border-bottom: 1px solid var(--grid); vertical-align: top; overflow-wrap: anywhere; }
.pg-table th { font-family: var(--mono); font-size: .75rem; text-transform: uppercase;
  color: var(--muted); }
.pg-table tr.denied td { background: #fdecef; }
.pg-json { max-height: 22rem; overflow: auto; background: #fffdf5; color: var(--ink);
  border: var(--bd-thin); border-radius: var(--r-sm); padding: .8rem; font-size: .78rem; }
.pg-gate { position: fixed; inset: 0; background: rgba(25,25,25,.55); display: grid;
  place-items: center; z-index: 50; padding: 1rem; }
.pg-gate[hidden] { display: none; }
.pg-gate form { background: var(--paper); border: var(--bd); border-radius: var(--r);
  box-shadow: var(--sh-lg); padding: 1.5rem; max-width: 30rem; width: 100%; }
.pg-gate h3 { margin: 0 0 .5rem; }
.pg-gate input[type=email] { width: 100%; box-sizing: border-box; font: 1rem var(--body);
  padding: .6rem; border: var(--bd-thin); border-radius: var(--r-sm); margin: .6rem 0; }
.pg-hp { position: absolute; left: -9999px; }
.pg-tabs { display: flex; flex-wrap: wrap; gap: .5rem; margin: 0 0 1.4rem; }
.pg-tab { font: 700 1rem var(--body); padding: .55rem 1.1rem; border: var(--bd);
  border-radius: 999px; background: var(--paper); cursor: pointer; color: var(--ink); }
.pg-tab[aria-selected=true] { background: var(--yellow); box-shadow: var(--sh-sm); }
.pg-form { display: grid; grid-template-columns: repeat(auto-fit, minmax(17rem, 1fr));
  gap: 1rem 1.6rem; margin: .4rem 0 0; }
.pg-form fieldset { border: var(--bd-thin); border-radius: var(--r-sm); padding: .6rem .9rem .8rem;
  margin: 0; }
.pg-form legend { font: 700 .78rem var(--mono); text-transform: uppercase; letter-spacing: .05em;
  padding: 0 .3rem; }
.pg-form label { display: flex; gap: .5rem; align-items: center; margin: .35rem 0;
  font-size: .92rem; }
.pg-form select, .pg-form input[type=number] { font: .92rem var(--body); padding: .25rem .4rem;
  border: var(--bd-thin); border-radius: 6px; }
.pg-form input[type=number] { width: 6rem; }
.pg-form textarea { width: 100%; box-sizing: border-box; min-height: 4.6rem;
  font: .84rem/1.45 var(--mono); padding: .4rem; border: var(--bd-thin); border-radius: 6px; }
.pg-feats { display: grid; grid-template-columns: repeat(auto-fit, minmax(16rem, 1fr));
  gap: .9rem; margin: 1rem 0; }
.pg-feat { border: var(--bd); border-radius: var(--r-sm); padding: .8rem .9rem;
  background: var(--paper); box-shadow: var(--sh-xs); }
.pg-feat.ai { border-color: var(--green); background: #eafaf3; }
.pg-feat h3 { font: 700 .95rem var(--mono); margin: 0 0 .15rem; overflow-wrap: anywhere; }
.pg-feat ul { margin: .4rem 0 0; padding-left: 1.1rem; font-size: .88rem; }
.pg-badge { display: inline-block; font: 700 .72rem var(--mono); text-transform: uppercase;
  letter-spacing: .05em; padding: .15rem .5rem; border-radius: 6px; border: 1px solid rgba(25,25,25,.15);
  margin: .35rem 0 0; background: var(--cream); }
.pg-feat.ai .pg-badge { background: var(--green); color: #fff; }
.pg-pre { white-space: pre-wrap; overflow-wrap: anywhere; max-height: 20rem; overflow: auto;
  background: #fffdf5; border: var(--bd-thin); border-radius: var(--r-sm); padding: .7rem;
  font-size: .78rem; margin: .4rem 0 0; }
.pg-more { margin: .7rem 0 0; }
.pg-more summary { cursor: pointer; font-weight: 600; }
</style>
"""

BODY = """
<main>
<section class="pg-hero">
  <div class="wrap">
    <span class="eyebrow">Playground</span>
    <h1>Run KeelSpec live</h1>
    <p class="lede">A real payments exception process, governed by KeelSpec: a workflow,
    an AI agent, three MCP tool servers and five policies. Change the rules, check them,
    then run the whole thing against a real model and decide the approval yourself.</p>
    <ol class="pg-steps">
      <li><b>1</b>Edit a policy, the agent or the workflow</li>
      <li><b>2</b>Validate and simulate (free, offline)</li>
      <li><b>3</b>Run it for real</li>
      <li><b>4</b>Approve or reject</li>
    </ol>
    <p class="pg-sub" style="margin-top:1rem">The data is synthetic and no money can move.
    Your copy is private to your browser and is deleted after 24 hours.
    New to KeelSpec? <a href="/get-started.html">The walkthrough</a> explains every part.
    To see AI approval of low-risk changes, open the factory tab below.</p>
  </div>
</section>

<section class="section" style="padding-top:1rem">
<div class="wrap">
  <div class="pg-tabs" role="tablist" aria-label="What to try">
    <button type="button" class="pg-tab" role="tab" id="pg-tab-agents" aria-selected="true"
      aria-controls="pg-view-agents">Governed agents</button>
    <button type="button" class="pg-tab" role="tab" id="pg-tab-factory" aria-selected="false"
      aria-controls="pg-view-factory">The factory: AI approval</button>
  </div>

  <div id="pg-view-factory" role="tabpanel" aria-labelledby="pg-tab-factory" hidden>
  <div class="pg-panel">
    <h2>The factory line</h2>
    <p class="pg-intro">Three features go down KeelSpec's line together, each in its own git
    worktree. For each proposed change, deterministic checks decide whether the AI approver
    may even be asked; anything they find goes to a person. Change the settings, run the
    line, and see who approves what, and why. Then CI's <code>merge-check</code> re-checks
    the AI-approved branch, before and after someone pushes to it.</p>
    <form id="pg-factory-form" class="pg-form">
      <fieldset>
        <legend>The features' risk</legend>
        <label><select id="pg-f-copy"><option value="low">low</option>
          <option value="high">high</option></select> Copy fix in receipts</label>
        <label><select id="pg-f-fx"><option value="low">low</option>
          <option value="high">high</option></select> FX rounding (src/payments/)</label>
        <label><select id="pg-f-cards"><option value="low">low</option>
          <option value="high" selected>high</option></select> Card spending limit</label>
        <label><input type="checkbox" id="pg-f-dep"> Copy fix also bumps a dependency</label>
      </fieldset>
      <fieldset>
        <legend>The policy (product.config.yaml)</legend>
        <label><input type="checkbox" id="pg-f-ai" checked> Low-risk tier allows AI approval</label>
        <label>Most changed lines <input type="number" id="pg-f-max" min="1" max="1000"
          value="300"></label>
        <label for="pg-f-esc" style="display:block">Escalate these paths to a person
          (one per line)</label>
        <textarea id="pg-f-esc" spellcheck="false">src/payments/**</textarea>
      </fieldset>
      <fieldset>
        <legend>The approver and CI</legend>
        <label><select id="pg-f-approver"><option value="yes">says yes</option>
          <option value="no">says no</option></select> when the AI approver is asked</label>
        <label><input type="checkbox" id="pg-f-tamper" checked> After approval, push one
          more commit to the branch</label>
        <p class="pg-sub">Dependency manifests, migrations, infrastructure, CI, credentials
        and agent configuration always escalate, whatever you set here.</p>
      </fieldset>
    </form>
    <div class="pg-buttons">
      <button type="button" class="btn btn-primary" id="pg-factory-run">Run the line</button>
      <button type="button" class="btn" id="pg-factory-defaults">Back to the defaults</button>
    </div>
    <p class="pg-sub">No model is called, so there is no cost and no email. The builder,
    critics and approver are scripted; the checks that decide the route are the real
    KeelSpec code, running on a real git repository. A run takes about ten seconds.</p>
    <div id="pg-factory-out"></div>
  </div>
  </div>

  <div id="pg-view-agents" role="tabpanel" aria-labelledby="pg-tab-agents">
  <p id="pg-loading" class="pg-note">Starting your copy of the example…</p>
  <noscript><p class="pg-note bad">The playground needs JavaScript.</p></noscript>

  <div id="pg-app" hidden>

  <div class="pg-panel">
    <h2>The workflow</h2>
    <p class="pg-intro">WF-payment-exception, as declared in your copy. The workflow fixes
    the route; the agent decides only inside <code>investigate</code>, and the model picks
    from a closed set at <code>classify</code>. The red step moves money, and the only way
    to it runs through a person.</p>
    <p class="pg-legend"><span class="l-walked">walked in this run</span>
    <span class="l-current">where it is now</span><span class="l-money">moves money</span></p>
    <div id="pg-flow" class="pg-flow"></div>
  </div>

  <div class="pg-panel">
    <h2>1. The spec</h2>
    <p class="pg-intro">Every file is plain Markdown with YAML frontmatter, as it would sit
    in your repository. Try deleting the <code>approve-repair</code> step from the
    workflow, or changing <code>POL-repair-needs-approval</code> to <code>allow</code>,
    then Validate.</p>
    <div class="pg-grid">
      <ul id="pg-files" class="pg-files" aria-label="Spec files"></ul>
      <div>
        <p id="pg-path" class="pg-path"></p>
        <textarea id="pg-editor" spellcheck="false" aria-label="File contents"></textarea>
        <div class="pg-buttons">
          <button type="button" class="btn btn-primary" id="pg-save">Save</button>
          <button type="button" class="btn" id="pg-new">New file</button>
          <button type="button" class="btn" id="pg-delete">Delete</button>
          <button type="button" class="btn" id="pg-reset">Reset to the example</button>
        </div>
        <div id="pg-edit-msg"></div>
      </div>
    </div>
  </div>

  <div class="pg-panel">
    <h2>2. Check it</h2>
    <p class="pg-intro"><strong>Validate</strong> is the CI gate: schema, references,
    policies and the workflow's paths, with stable PAC codes. <strong>Simulate</strong>
    runs every scenario against a scripted model, offline: the same check you would run
    on every pull request.</p>
    <div class="pg-buttons">
      <button type="button" class="btn btn-primary" id="pg-validate">Validate</button>
      <button type="button" class="btn" id="pg-simulate">Simulate every scenario</button>
    </div>
    <div id="pg-results"></div>
  </div>

  <div class="pg-panel">
    <h2>3. Run it for real</h2>
    <p class="pg-intro">This runs the workflow against the real tool servers and a real
    model. Every tool call the agent makes is decided by policy first. When it reaches
    the approval step it stops and waits for you.</p>
    <p class="pg-intro">The agent and the workflow are marked <code>criticality: high</code>,
    which in production keeps their model calls on in-infrastructure models. The playground's data is
    synthetic and no money can move, so a live run here is sent as non-critical and may be
    served by a vendor model.</p>
    <div class="pg-run-row">
      <label for="pg-case">Case</label>
      <select id="pg-case"></select>
      <button type="button" class="btn btn-primary" id="pg-run-btn">Run the workflow</button>
    </div>
    <div id="pg-run-limits"></div>
    <div id="pg-run"></div>
  </div>

  <div class="pg-panel">
    <h2>4. What an auditor sees</h2>
    <p class="pg-intro">The agent inventory and an evidence record, generated from your copy
    of the spec.</p>
    <div class="pg-buttons">
      <button type="button" class="btn" id="pg-inventory">Agent inventory</button>
      <button type="button" class="btn" id="pg-evidence">Evidence record</button>
    </div>
    <div id="pg-extra"></div>
  </div>

  </div>
  </div>
</div>
</section>

<div id="pg-gate" class="pg-gate" hidden>
  <form id="pg-gate-form">
    <h3>One thing before a live run</h3>
    <p>Live runs use a real model, so we ask for an email address. We will send you the
    occasional KeelSpec update; unsubscribe any time.</p>
    <label for="pg-gate-email">Work email</label>
    <input type="email" id="pg-gate-email" required autocomplete="email" maxlength="254">
    <input type="text" id="pg-gate-company" class="pg-hp" tabindex="-1" autocomplete="off"
      aria-hidden="true">
    <div class="pg-buttons">
      <button type="submit" class="btn btn-primary">Start the run</button>
      <button type="button" class="btn" id="pg-gate-cancel">Cancel</button>
    </div>
    <div id="pg-gate-msg"></div>
    <p class="pg-sub">See the <a href="/privacy.html">privacy notice</a>.</p>
  </form>
</div>
</main>
"""


def extra_head() -> str:
    return CSS + f'<script src="/playground.js?v={js_version()}" defer></script>'
