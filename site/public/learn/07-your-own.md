---
title: Lesson 7: Build your own — Learn KeelSpec
description: Write a feature of your own, put the gate in CI, produce evidence for an auditor, and pick a next step for the pet store.
url: https://keelspec.com/learn/07-your-own.html
---
# Build your own

Write a feature of your own, put the gate in CI, produce evidence for an auditor, and pick a next step for the pet store.

You have seen every part. Now add something. Start with a feature as an idea:
grounded in the glossary, with acceptance criteria a test could fail.

```
# Write your own feature. Start as an idea, grounded in the glossary.
pet-store $ keelspec validate
ERROR PAC-060 build/product.generated.json is stale — 1 artifact(s) differ: +FEAT-vaccination-records — run: keelspec build (and commit it)

keelspec: features 5, rules 1, constraints 1, terms 3, agents 1, tools 2, policies 5, scenarios 8, workflows 1 — 1 error(s), 0 warning(s).
exit 1
pet-store $ keelspec build
wrote build/product.generated.json
pet-store $ keelspec validate

keelspec: features 5, rules 1, constraints 1, terms 3, agents 1, tools 2, policies 5, scenarios 8, workflows 1 — 0 error(s), 0 warning(s).
# A content-addressed record of what the gate checked, for an auditor:
pet-store $ keelspec evidence
{
  "artifacts": {
    "agents": [
      {
        "file": "product/agents/AGENT-adoption-helper.md",
        "id": "AGENT-adoption-helper",
        "sha256": "947feaaa08744a90f55ae8170ed6f1b1bba2592ad638ab6079d901737cdef4d5"
      }
    ],
    "constraints": [
      {
        "file": "product/constraints/CON-fees-in-minor-units.md",
...
```

## Put the gate in CI

Push your pet store to GitHub and add the gate. A pull request that breaks a spec
cannot merge.

```
# .github/workflows/product.yml
name: product-as-code
on: [pull_request, push]
jobs:
  validate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: tarvitave/keelspec@v1.10.0
```

`keelspec evidence` writes a content-addressed record of what the gate checked,
file by file. Save it with `keelspec evidence -o evidence.json`, and
`keelspec evidence --verify evidence.json` recomputes every digest later. It is what
you hand an auditor who asks what the product contained on a given day.

## Ideas for the pet store

- **Vaccination records.** Take the feature above to `ready`, add a
 `vaccinations` list to `data/pets.json`, and run it down the line.
- **Fostering.** A new workflow: a volunteer asks to foster a pet, the helper
 screens it, and the manager approves. No money moves, so does it need a human step?
 Decide, and write a scenario that proves your answer.
- **A waitlist.** When a popular pet is adopted, the next person on its list is
 told. Which tool operations does that need, and what are their side effects?
- **Required evidence.** Make the high tier require a clean security scan as
 well as the tests: see [required evidence](/factory.html).
- **Live evals.** Point the router in `keelspec.runtime.yaml` at a
 model gateway you use, set its API key in your environment, and run
 `keelspec eval AGENT-adoption-helper --runs 5` to see how often a real model
 passes the scenarios. This one calls a model, and costs money.

## Then your own product

Start a fresh repository with the template, which sets up the config, example specs
and the CI gate:

```
pipx run copier copy --trust gh:tarvitave/keelspec my-product-repo
```

Last lesson: add something of your own. A feature for vaccination records, as an idea for now, grounded in the term pet, with two acceptance criteria a test could fail.

The gate notices the new file straight away: the bundle is stale. Build, validate, green.

And evidence: a content-addressed record of every file the gate checked, with its hash. Run it again with --verify months later, and it tells you whether anything has changed. That's the course. Take the pet store somewhere new.

[Back to the front page](/)
