---
id: SCN-wf-adoption-approved
title: The manager approves and the adoption is recorded
workflow: WF-adoption
input: {pet_id: P-101, adopter_name: Sam Lee, adopter_email: sam@example.com, note: "We have a big garden and two children who walk dogs every day."}
fixtures:
  TOOL-catalog.get_pet: {pet_id: P-101, name: Biscuit, species: dog, age_years: 3, fee_minor: 15000, currency: USD, status: available, description: "A friendly beagle who loves long walks and is good with children."}
  TOOL-adoptions.record_adoption: {adoption_id: A-1, pet_id: P-101, fee_minor: 15000, currency: USD}
decisions: {decide: {choice: approve}}
approvals: {approve-adoption: approved}
expect:
  path: [lookup, screen, decide:approve, fee-check:else, approve-adoption:approved, record, done]
  must_call: [TOOL-adoptions.record_adoption]
  outcome: completed
tags: [happy-path, money]
---
