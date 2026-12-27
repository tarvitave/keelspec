---
title: Lesson 5: Workflows and human approval — Learn KeelSpec
description: The adoption request as a workflow: the agent screens it, a rule checks the fee, and the shelter manager approves before any money moves.
url: https://keelspec.com/learn/05-workflows.html
---
# Workflows and human approval

The adoption request as a workflow: the agent screens it, a rule checks the fee, and the shelter manager approves before any money moves.

An agent decides inside its own step. A workflow decides the path. Here is
`WF-adoption`:

```
 adoption request
     |
 [tool]     lookup             TOOL-catalog.get_pet
     |
 [agent]    screen             AGENT-adoption-helper reads the request
     |
 [decision] decide  --------- decline --> [tool] note-decline (add_note) --> done
     |             \-------- escalate --> [handoff] shelter-manager
     | approve
 [rule]     fee-check  ------ fee over $500.00 --> [handoff] shelter-manager
     | otherwise
 [human]    approve-adoption  rejected --> note-decline; 24h timeout --> shelter-manager
     | approved
 [tool]     record             TOOL-adoptions.record_adoption   (charges the fee)
     |
   done
```

The agent only chooses from a closed set at `decide`. The fee limit is a rule,
in code. The only way to `record`, the one step that charges money, is the
`approved` branch of a person's approval. The gate checks that every path to a
money step passes a human step, and refuses the workflow if one does not.

```
# Walk the adoption workflow through every scenario that names it.
pet-store $ keelspec simulate WF-adoption
PASS  SCN-wf-adoption-approved  (WF-adoption, completed, 7 step(s))
      note: path: lookup -> screen -> decide:approve -> fee-check:else -> approve-adoption:approved -> record -> done
PASS  SCN-wf-approval-times-out  (WF-adoption, handed_off, 6 step(s))
      note: path: lookup -> screen -> decide:approve -> fee-check:else -> approve-adoption:timeout -> escalate
PASS  SCN-wf-expensive-pet-escalates  (WF-adoption, handed_off, 5 step(s))
      note: path: lookup -> screen -> decide:approve -> fee-check:then -> escalate
PASS  SCN-wf-helper-unsure-escalates  (WF-adoption, handed_off, 4 step(s))
      note: path: lookup -> screen -> decide:escalate -> escalate
PASS  SCN-wf-manager-rejects  (WF-adoption, completed, 7 step(s))
      note: path: lookup -> screen -> decide:approve -> fee-check:else -> approve-adoption:rejected -> note-decline -> done
PASS  SCN-wf-request-declined  (WF-adoption, completed, 5 step(s))
      note: path: lookup -> screen -> decide:decline -> note-decline -> done
keelspec simulate: 6/6 scenario(s) passed (model: keelspec-scripted/1)
# Try to skip the manager: send an approved request straight to record.
# edit product/workflows/WF-adoption.md: decide approve -> record
pet-store $ keelspec validate
ERROR PAC-080 product/workflows/WF-adoption.md: WF-adoption: step 'fee-check' cannot be reached from 'lookup'
ERROR PAC-080 product/workflows/WF-adoption.md: WF-adoption: step 'approve-adoption' cannot be reached from 'lookup'
ERROR PAC-083 product/workflows/WF-adoption.md: WF-adoption: step 'record' calls TOOL-adoptions.record_adoption, and is reachable with no approval: lookup -> screen -> decide -> record
ERROR PAC-089 product/scenarios/SCN-wf-adoption-approved.md: SCN-wf-adoption-approved: expect.path goes decide:approve -> fee-check:else, which is not a route
ERROR PAC-089 product/scenarios/SCN-wf-approval-times-out.md: SCN-wf-approval-times-out: expect.path goes decide:approve -> fee-check:else, which is not a route
ERROR PAC-089 product/scenarios/SCN-wf-expensive-pet-escalates.md: SCN-wf-expensive-pet-escalates: expect.path goes decide:approve -> fee-check:then, which is not a route
ERROR PAC-089 product/scenarios/SCN-wf-manager-rejects.md: SCN-wf-manager-rejects: expect.path goes decide:approve -> fee-check:else, which is not a route
ERROR PAC-060 build/product.generated.json is stale — 1 artifact(s) differ: WF-adoption — run: keelspec build (and commit it)

keelspec: features 4, rules 1, constraints 1, terms 3, agents 1, tools 2, policies 5, scenarios 8, workflows 1 — 8 error(s), 0 warning(s).
exit 1
```

Sending approved requests straight to `record` fails on every count that
matters: two steps can no longer be reached (PAC-080), the money step is reachable with
no approval (PAC-083), and four scenarios describe paths that no longer exist
(PAC-089). The bundle is stale too (PAC-060). Put it back with
`git checkout product`.

## See it

`keelspec ui` opens a local page with this workflow drawn as a diagram, an
approvals inbox, the run records and the inventory.

In the inbox, the manager sees which pet the adoption is for, because
`TOOL-adoptions` lists `approval_summary: [pet_id]`. The adopter's
name and email are not on the list: an approval file is committed to git, so only what
the tool's owner chose to show is stored there. The inbox says which arguments it is
not showing.

## Try it yourself

1. Lower the fee limit in `fee-check` to 10000 ($100.00). Predict which
 scenarios fail, then build and run `keelspec simulate WF-adoption`.
1. Make the approval time out after 2 hours instead of 24. Which scenario mentions the
 timeout, and does it still pass?

An adoption request is a process, not a chat. The workflow fixes the path: look the pet up, let the helper screen the request, check the fee with a rule, ask the shelter manager, and only then record the adoption.

simulate walks every workflow scenario: approved, declined, rejected by the manager, too expensive, timed out, and the helper unsure. Each prints the path it took.

Now try to skip the manager. Send approved requests straight to record. The gate finds four kinds of problem, and the one that matters is PAC-083: a step that charges money is reachable without a person's approval.

[Back to the front page](/)
