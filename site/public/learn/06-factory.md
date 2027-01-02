---
title: Lesson 6: The factory line: agents change code — Learn KeelSpec
description: Run two ready features down the line: a coding agent writes each change, critics and the app's tests check it, and the gate decides who must approve.
url: https://keelspec.com/learn/06-factory.html
---
# The factory line: agents change code

Run two ready features down the line: a coding agent writes each change, critics and the app's tests check it, and the gate decides who must approve.

Two features in `product/features/` have `status: ready`:

- `FEAT-search-by-species`, `risk: low`: filter the pet list.
- `FEAT-senior-pet-fee-waiver`, `risk: high`: pets aged ten or more are
 free to adopt.

The `delivery` block in `product.config.yaml` says how the line treats a
change:

```
delivery:
  tiers:
    - name: high                  # risk: high scores 5
      min_score: 5
      approvers: [shelter-manager]
      mutation_waived: "a teaching example: no mutation tool is set up for it"
    - name: light
      min_score: 0
      ai_approval: true           # a clean, low-risk change may be approved by AI
  escalate:
    - name: fees
      paths: ["petstore/adoptions.py"]
      reason: adoption fees are money
  checks:
    fast: python -m compileall -q petstore
    full: python -m unittest discover -s tests -q
```

## Run the line

```
keelspec line --status ready --builder claude-code --branch
```

Each feature runs in its own git worktree, through Understand, Disambiguate, Design,
Develop (Claude Code writes the change), Clean, Test and Verify, where critics try to
refute it and the app's own tests run. Your working tree is never touched; each
proposal lands on a branch `keelspec/<feature>`. By default two features run
at once; the replay uses `--parallel 1` so its output reads in order.

**About this replay.** Every KeelSpec step in it ran for real, as did the
app's tests on each change. The builder is a scripted stand-in for the
`claude` CLI that makes a fixed edit per feature, and the critics and the AI
approver are KeelSpec's offline stub, which says yes when asked. On your machine, Claude
Code writes the change and calls models on your account. To walk the line with no model
at all, run `keelspec line --status ready --dry-run`: the stations run on the
stub, but nothing writes code.

```
# Two features are ready. Run them down the line together.
pet-store $ keelspec line --status ready --parallel 1 --builder claude-code --branch
── [FEAT-search-by-species] risk tier: light (score 0)
── [FEAT-search-by-species] checks: checks join Verify
── [FEAT-search-by-species] Understand
── [FEAT-search-by-species] Disambiguate
── [FEAT-search-by-species] Design
── [FEAT-search-by-species] Develop
── [FEAT-search-by-species] Clean
── [FEAT-search-by-species] Test
── [FEAT-search-by-species] Verify
── [FEAT-search-by-species] Report
── [FEAT-search-by-species] approval: AI approver (low risk)
── [FEAT-search-by-species] the change is saved as ~/pet-store/.keelspec/runs/FEAT-search-by-species-20261224T090000Z.patch
── [FEAT-search-by-species] your working tree was not touched (pass --write to apply it)
── [FEAT-search-by-species] run saved to ~/pet-store/.keelspec/runs/FEAT-search-by-species-20261224T090000Z.json
── [FEAT-search-by-species] branch keelspec/FEAT-search-by-species: the change and its run record, ready to push
── [FEAT-search-by-species] proposed, approval: ai
── [FEAT-senior-pet-fee-waiver] risk tier: high (score 5)
── [FEAT-senior-pet-fee-waiver] checks: checks join Verify
── [FEAT-senior-pet-fee-waiver] Understand
── [FEAT-senior-pet-fee-waiver] Disambiguate
Human gate: the spec needs accepting by shelter-manager.
Complete ~/pet-store/.keelspec/disambiguations/FEAT-senior-pet-fee-waiver.json, then run this again.
── [FEAT-senior-pet-fee-waiver] run saved to ~/pet-store/.keelspec/runs/FEAT-senior-pet-fee-waiver-20261224T090000Z.json
── [FEAT-senior-pet-fee-waiver] blocked
FEAT-search-by-species      proposed (AI-approved)  branch keelspec/FEAT-search-by-species
FEAT-senior-pet-fee-waiver  blocked  -- the builder and every critic share a model vendor (anthropic); add --cross-provider for a critic outside the builder's family

0 proposal(s) waiting for a person.
exit 1
# The fee waiver is high risk: the shelter manager accepts its spec first.
pet-store $ cat .keelspec/disambiguations/FEAT-senior-pet-fee-waiver.json
{
  "feature": "FEAT-senior-pet-fee-waiver",
  "status": "pending",
  "instructions": "Fill in every \"answer\". Each listed role must then put a name in \"by\" to accept the spec. Re-run orchestrate when done.",
  "approvals": [
    {
      "role": "shelter-manager",
      "by": "",
      "at": ""
    }
  ],
  "questions": []
}
# edit that file: put the manager's name in "by", then run it again
pet-store $ keelspec line FEAT-senior-pet-fee-waiver --builder claude-code --branch
── [FEAT-senior-pet-fee-waiver] risk tier: high (score 5)
── [FEAT-senior-pet-fee-waiver] checks: checks join Verify
── [FEAT-senior-pet-fee-waiver] Understand
── [FEAT-senior-pet-fee-waiver] Disambiguate
── [FEAT-senior-pet-fee-waiver] Design
── [FEAT-senior-pet-fee-waiver] Develop
── [FEAT-senior-pet-fee-waiver] Clean
── [FEAT-senior-pet-fee-waiver] Test
── [FEAT-senior-pet-fee-waiver] Verify
── [FEAT-senior-pet-fee-waiver] Report
── [FEAT-senior-pet-fee-waiver] approval: needs a person -- its risk tier does not allow AI approval (high); escalation rule 'fees': adoption fees are money (petstore/adoptions.py)
── [FEAT-senior-pet-fee-waiver] the change is saved as ~/pet-store/.keelspec/runs/FEAT-senior-pet-fee-waiver-20261224T090000Z.patch
── [FEAT-senior-pet-fee-waiver] your working tree was not touched (pass --write to apply it)
── [FEAT-senior-pet-fee-waiver] run saved to ~/pet-store/.keelspec/runs/FEAT-senior-pet-fee-waiver-20261224T090000Z.json
── [FEAT-senior-pet-fee-waiver] branch keelspec/FEAT-senior-pet-fee-waiver: the change and its run record, ready to push
── [FEAT-senior-pet-fee-waiver] proposed, approval: human
FEAT-search-by-species      proposed (AI-approved)  branch keelspec/FEAT-search-by-species
FEAT-senior-pet-fee-waiver  proposed (needs review)  branch keelspec/FEAT-senior-pet-fee-waiver

1 proposal(s) waiting for a person.
# The ledger: who has to look at what.
pet-store $ keelspec line
FEAT-search-by-species      proposed (AI-approved)  branch keelspec/FEAT-search-by-species
FEAT-senior-pet-fee-waiver  proposed (needs review)  branch keelspec/FEAT-senior-pet-fee-waiver

1 proposal(s) waiting for a person.
# In CI, on the pull request for the AI-approved branch:
ci $ keelspec merge-check --base origin/main
merge-check: FEAT-search-by-species-20261224T090000Z is AI-approved and low risk; the pull request may merge without a person's review
# Dana reviews the fee waiver's pull request, and marks it done:
pet-store $ keelspec line --reviewed FEAT-senior-pet-fee-waiver --by "Dana Ops"
FEAT-senior-pet-fee-waiver: reviewed
```

## What happened

- **Search by species** was low risk, every critic and check passed, and it
 touched no escalated path, so the AI approver was asked and said yes. In CI,
 `keelspec merge-check` re-derived all of that from the branch itself, and
 says the pull request may merge without a person's review.
- **The fee waiver** stopped at the human gate before any code was written:
 a high-risk spec needs accepting by its approver. Once Dana accepted it, it was
 built, and it went to a person for two reasons: its tier does not allow AI approval,
 and it changes `petstore/adoptions.py`, where fees live.

To let CI merge AI-approved pull requests, add the workflow from the
[factory page](/factory.html). Without it, every proposal waits for a person,
as it always did.

## Try it yourself

1. Set `risk: high` on `FEAT-search-by-species`. Where does it stop now?
1. Add `petstore/api.py` to the `fees` escalation rule. Search by species
 touches it: what does the approval line say?
1. With Claude Code installed, run the line for real and read the run record in
 `.keelspec/runs/`.

This is the factory. Two features are ready: a low-risk search filter, and a high-risk fee waiver. One command runs both down the line, each in its own worktree, and puts each proposal on a branch.

Search by species goes all the way through: the change is written, the critics and the shelter's own tests pass, and because it's low risk and touches nothing sensitive, the AI approver signs it off. The fee waiver stops at the human gate. A high-risk spec needs its approver to accept it before any code is written.

Dana, the shelter manager, puts her name in the file, and we run it again. Now it's built, and it goes to a person: its tier doesn't allow AI approval, and it touches the file where fees live.

In CI, merge-check trusts nothing the line wrote down. It re-derives everything from the branch, and only then says the search change may merge without a review. Dana reviews the fee waiver herself, and marks it done.

[Back to the front page](/)
