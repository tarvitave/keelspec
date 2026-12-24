---
id: FEAT-adopt-a-pet
title: Adopt a pet and pay its fee
status: shipped
risk: high
grounding: [BR-one-home-per-pet, CON-fees-in-minor-units, TERM-adoption, TERM-adoption-fee]
acceptance:
  - "POST /adoptions with a pet_id, an adopter_name and an adopter_email records the adoption, charges the pet's fee_minor and marks the pet adopted."
  - "Adopting a pet that is not available is refused with 400 and changes nothing (BR-one-home-per-pet)."
  - "An adopter needs a non-blank name and an email address with an @ in it."
---
`petstore/adoptions.py` moves money, so `delivery.escalate` sends every change to it to a person.
