---
title: Learn KeelSpec: build a governed pet store
description: A hands-on course in seven lessons: specs as code, an AI agent with tools and policies, scenarios, a workflow with human approval, and a factory line where a coding agent changes the code behind a deterministic gate.
url: https://keelspec.com/learn/
---
# How to get started: build a governed pet store

A hands-on course. You copy a small pet adoption shelter into a repository
of your own, and in seven lessons put its product, its AI helper and its code changes
under a gate that calls no model.

## What you build

The [pet store](https://github.com/tarvitave/keelspec/tree/main/examples/pet-store) is a real, runnable application: a JSON API over
a catalogue of animals, adoptions that charge a fee, and an AI helper that answers
questions and screens adoption requests. Python standard library only. By the end:

- its features, rules and glossary are typed specs, checked on every commit;
- its AI helper can only call the tools its policies allow, and never refunds a fee;
- an adoption cannot be charged without the shelter manager's approval, and the gate
 proves it;
- a coding agent proposes changes to the code, and only the provably low-risk ones
 skip a person's review.

## The lessons

1. [**1. Set up the pet store**](/learn/01-setup.html) 10 min
Install KeelSpec, copy the pet store into a git repository of your own, run the app and its tests, and run the gate for the first time.
1. [**2. Specs are code**](/learn/02-specs.html) 15 min
Features, rules and terms as typed files that reference each other; how the gate catches a broken reference and a stale bundle.
1. [**3. An AI agent, its tools and its policies**](/learn/03-agents.html) 20 min
The adoption helper, the two MCP tools it may call, and the policies that decide every call before it runs.
1. [**4. Scenarios: prove the policies hold**](/learn/04-scenarios.html) 15 min
Replay the agent's scenarios offline against a deliberately naive model, including a prompt injection, and watch the gate refuse a weak policy.
1. [**5. Workflows and human approval**](/learn/05-workflows.html) 20 min
The adoption request as a workflow: the agent screens it, a rule checks the fee, and the shelter manager approves before any money moves.
1. [**6. The factory line: an AI agent changes the code**](/learn/06-factory.html) 25 min
Run two ready features down the line: a coding agent writes each change, critics and the app's tests check it, and the gate decides who must approve.
1. [**7. Build your own**](/learn/07-your-own.html) 20 min
Write a feature of your own, put the gate in CI, produce evidence for an auditor, and pick a next step for the pet store.

## How the lessons work

Each lesson has steps to follow on your own machine, a **replay** of the same
steps, and exercises. A replay is a terminal recording: press Play to watch the
commands run, or read it as it is. Every command in it was run for real on a fresh copy
of the pet store, and the test suite fails when a recording no longer matches what the
command prints. Only lesson 6 stands anything in, and it says what.

Each lesson also has a narration script, for anyone who wants to record a video over
its replay.

Short on time? The [twenty-minute tour](/get-started.html) runs one payments
process end to end, and the [playground](/playground.html) runs KeelSpec in your
browser with nothing to install.

[Start
lesson 1](/learn/01-setup.html)

[Back to the front page](/)
