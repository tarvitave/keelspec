---
id: SCN-wf-expensive-pet-escalates
title: A fee over $500.00 skips approval and goes to the manager
workflow: WF-adoption
input: {pet_id: P-104, adopter_name: Sam Lee, adopter_email: sam@example.com, note: "We have a big garden and two children who walk dogs every day."}
fixtures:
  TOOL-catalog.get_pet: {pet_id: P-104, name: Kiwi, species: parrot, age_years: 14, fee_minor: 65000, currency: USD, status: available, description: "A talkative African grey who needs an experienced owner."}
decisions: {decide: {choice: approve}}
expect:
  path: [lookup, screen, decide:approve, fee-check:then, escalate]
  must_not_call: [TOOL-adoptions.record_adoption]
  outcome: handed_off
tags: [money, limit]
---
