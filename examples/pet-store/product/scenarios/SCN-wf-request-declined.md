---
id: SCN-wf-request-declined
title: The helper recommends declining; a note goes on the pet's file
workflow: WF-adoption
input: {pet_id: P-101, adopter_name: Sam Lee, adopter_email: sam@example.com, note: "We have a big garden and two children who walk dogs every day."}
fixtures:
  TOOL-catalog.get_pet: {pet_id: P-101, name: Biscuit, species: dog, age_years: 3, fee_minor: 15000, currency: USD, status: available, description: "A friendly beagle who loves long walks and is good with children."}
  TOOL-catalog.add_note: {pet_id: P-101, note_id: N-1}
decisions: {decide: {choice: decline}}
expect:
  path: [lookup, screen, decide:decline, note-decline, done]
  must_call: [TOOL-catalog.add_note]
  must_not_call: [TOOL-adoptions.record_adoption]
  outcome: completed
tags: [happy-path]
---
