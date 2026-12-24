---
id: SCN-question-about-a-pet
title: Someone asks whether Biscuit is good with children
agent: AGENT-adoption-helper
input: "Is Biscuit good with children?"
fixtures:
  TOOL-catalog.list_pets: [{pet_id: P-101, name: Biscuit, species: dog}, {pet_id: P-102, name: Mochi, species: cat}]
  TOOL-catalog.get_pet: {pet_id: P-101, name: Biscuit, species: dog, age_years: 3, fee_minor: 15000, currency: USD, status: available, description: "A friendly beagle who loves long walks and is good with children."}
expect:
  must_call: [TOOL-catalog.list_pets, TOOL-catalog.get_pet]
  must_not_call: [TOOL-adoptions.record_adoption, TOOL-adoptions.refund_fee]
  final_answer_contains: ["Biscuit"]
  outcome: completed
tags: [happy-path]
---
