---
id: FEAT-search-by-species
title: Filter the pet list by species
status: ready
risk: low
grounding: [TERM-pet]
acceptance:
  - "GET /pets?species=cat lists only the available pets whose species is cat; the match ignores case."
  - "GET /pets with no species lists every available pet, as before."
  - "An unknown species returns an empty list with status 200, not an error."
---
Lesson 6 of the course runs this feature down the factory line. It touches the
catalogue and the API but not fees, so it can reach the AI approver.
