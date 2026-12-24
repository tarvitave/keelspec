---
id: FEAT-senior-pet-fee-waiver
title: Waive the adoption fee for senior pets
status: ready
risk: high
grounding: [CON-fees-in-minor-units, TERM-adoption-fee]
acceptance:
  - "A pet aged 10 years or more is adopted for a fee of 0; the adoption record still says fee_minor 0 and the currency."
  - "Pets under 10 years old are charged their fee_minor exactly as before."
---
The same lesson runs this one too. It changes `petstore/adoptions.py`, so it goes to
the shelter manager whatever the AI approver would have said.
