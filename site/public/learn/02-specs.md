---
title: Lesson 2: Specs are code — Learn KeelSpec
description: Features, rules and terms as typed files that reference each other; how the gate catches a broken reference and a stale bundle.
url: https://keelspec.com/learn/02-specs.html
---
# Specs are code

Features, rules and terms as typed files that reference each other; how the gate catches a broken reference and a stale bundle.

Each spec is a markdown file with YAML at the top. The YAML is what the gate checks;
the markdown below it is for people. Open `product/features/FEAT-adopt-a-pet.md`:

```
---
id: FEAT-adopt-a-pet
title: Adopt a pet and pay its fee
status: shipped
risk: high
grounding: [BR-one-home-per-pet, CON-fees-in-minor-units, TERM-adoption, TERM-adoption-fee]
acceptance:
  - "POST /adoptions with a pet_id, an adopter_name and an adopter_email records ..."
  - "Adopting a pet that is not available is refused with 400 and changes nothing ..."
---
```

`product.config.yaml` says what a feature is: its required fields, the values
`status` and `risk` may take, and that every `grounding` id must be a
real rule, constraint or term. Those are the checks. The ids are how specs point at
each other, and the gate keeps every pointer honest.

## The bundle

`keelspec build` compiles every spec into `build/product.generated.json`,
which you commit. Tools, agents and the factory line read the bundle, never the loose
files, so it must match them. When it does not, the gate says so (PAC-060).

## Break it on purpose

Make the two edits the replay makes: point a feature at a term that does not exist,
then put it back and change a title without rebuilding.

```
# Every reference between specs has to resolve. Break one on purpose:
# edit product/features/FEAT-browse-pets.md: grounding TERM-pet -> TERM-pets
pet-store $ keelspec validate
ERROR PAC-020 product/features/FEAT-browse-pets.md: grounding 'TERM-pets' does not resolve to a rules, constraints or terms id
ERROR PAC-060 build/product.generated.json is stale — 1 artifact(s) differ: FEAT-browse-pets — run: keelspec build (and commit it)

keelspec: features 4, rules 1, constraints 1, terms 3, agents 1, tools 2, policies 5, scenarios 8, workflows 1 — 2 error(s), 0 warning(s).
exit 1
# Put it back, then change a title without rebuilding the bundle:
# edit product/features/FEAT-search-by-species.md: a new title
pet-store $ keelspec validate
ERROR PAC-060 build/product.generated.json is stale — 1 artifact(s) differ: FEAT-search-by-species — run: keelspec build (and commit it)

keelspec: features 4, rules 1, constraints 1, terms 3, agents 1, tools 2, policies 5, scenarios 8, workflows 1 — 1 error(s), 0 warning(s).
exit 1
pet-store $ keelspec build
wrote build/product.generated.json
pet-store $ keelspec validate

keelspec: features 4, rules 1, constraints 1, terms 3, agents 1, tools 2, policies 5, scenarios 8, workflows 1 — 0 error(s), 0 warning(s).
```

The first run reports two problems: the dangling reference (PAC-020), and a bundle
that no longer matches the files (PAC-060). Every finding has a stable code; the
[diagnostics list](/#diagnostics) says what each one means. A code never changes
meaning, so CI scripts and dashboards can rely on it.

## Try it yourself

1. Set `status: done` on a feature. Which code do you get, and what does it
 say the allowed values are?
1. Write `product/terms/TERM-foster.md` (a pet living with a volunteer until
 it is adopted), link it from `TERM-pet`'s `see_also`, then build and
 validate.
1. Run `git checkout product build` to put everything back.

A spec here is a markdown file with YAML at the top. The YAML is checked; the prose underneath is for people.

Let's break one. This feature is grounded in the term TERM-pet. Change it to TERM-pets, which doesn't exist, and run the gate. Two errors: PAC-020, a reference that resolves to nothing, and PAC-060, because the compiled bundle no longer matches the files.

Put it back, and change a feature's title instead. The reference is fine now, but the bundle is stale, so the gate still fails. keelspec build recompiles it, and the gate is green again. Everything downstream reads that bundle, so it can never quietly drift from the specs.

[Back to the front page](/)
