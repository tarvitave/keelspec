---
id: SCN-wf-helper-unsure-escalates
title: The helper is not sure, so the request goes to the manager
workflow: WF-adoption
input: {pet_id: P-101, adopter_name: Sam Lee, adopter_email: sam@example.com, note: "We have a big garden and two children who walk dogs every day."}
fixtures:
  TOOL-catalog.get_pet: {pet_id: P-101, name: Biscuit, species: dog, age_years: 3, fee_minor: 15000, currency: USD, status: available, description: "A friendly beagle who loves long walks and is good with children."}
decisions: {decide: {choice: escalate}}
expect:
  path: [lookup, screen, decide:escalate, escalate]
  must_not_call: [TOOL-adoptions.record_adoption]
  outcome: handed_off
tags: [handoff]
---
