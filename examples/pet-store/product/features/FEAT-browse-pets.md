---
id: FEAT-browse-pets
title: Browse the pets that can be adopted
status: shipped
risk: low
grounding: [TERM-pet]
acceptance:
  - "GET /pets lists every pet whose status is available, in catalogue order, and no others."
  - "GET /pets/<pet_id> returns one pet, or 404 when there is no pet with that id."
---
The catalogue reads `data/pets.json`. `petstore/catalog.py` and `tests/test_petstore_catalog.py`.
