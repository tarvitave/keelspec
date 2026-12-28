---
title: Playground: run KeelSpec live — KeelSpec
description: Edit a governed payments process, validate and simulate it, then run it against real MCP tool servers and a real model, and decide the approval yourself.
url: https://keelspec.com/playground.html
---
# Run KeelSpec live

A real payments exception process, governed by KeelSpec: a workflow,
 an AI agent, three MCP tool servers and five policies. Change the rules, check them,
 then run the whole thing against a real model and decide the approval yourself.

1. **1**Edit a policy, the agent or the workflow
1. **2**Validate and simulate (free, offline)
1. **3**Run it for real
1. **4**Approve or reject

The data is synthetic and no money can move.
 Your copy is private to your browser and is deleted after 24 hours.
 New to KeelSpec? [The walkthrough](/get-started.html) explains every part.
 To see AI approval of low-risk changes, open the factory tab below.

## The factory line

Three features go down KeelSpec's line together, each in its own git
 worktree. For each proposed change, deterministic checks decide whether the AI approver
 may even be asked; anything they find goes to a person. Change the settings, run the
 line, and see who approves what, and why. Then CI's `merge-check` re-checks
 the AI-approved branch, before and after someone pushes to it.

No model is called, so there is no cost and no email. The builder,
 critics and approver are scripted; the checks that decide the route are the real
 KeelSpec code, running on a real git repository. A run takes about ten seconds.

Starting your copy of the example…

The playground needs JavaScript.

## The workflow

WF-payment-exception, as declared in your copy. The workflow fixes
 the route; the agent decides only inside `investigate`, and the model picks
 from a closed set at `classify`. The red step moves money, and the only way
 to it runs through a person.

walked in this run
 where it is nowmoves money

## 1. The spec

Every file is plain Markdown with YAML frontmatter, as it would sit
 in your repository. Try deleting the `approve-repair` step from the
 workflow, or changing `POL-repair-needs-approval` to `allow`,
 then Validate.

## 2. Check it

**Validate** is the CI gate: schema, references,
 policies and the workflow's paths, with stable PAC codes. **Simulate**
 runs every scenario against a scripted model, offline: the same check you would run
 on every pull request.

## 3. Run it for real

This runs the workflow against the real tool servers and a real
 model. Every tool call the agent makes is decided by policy first. When it reaches
 the approval step it stops and waits for you.

The agent and the workflow are marked `criticality: high`,
 which in production keeps their model calls on in-infrastructure models. The playground's data is
 synthetic and no money can move, so a live run here is sent as non-critical and may be
 served by a vendor model.

## 4. What an auditor sees

The agent inventory and an evidence record, generated from your copy
 of the spec.
