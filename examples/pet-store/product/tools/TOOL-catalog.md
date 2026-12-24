---
id: TOOL-catalog
title: Shelter pet catalogue
transport: stdio
server: {command: python, args: ["-m", "shelter_server", "catalog"]}
operations:
  - name: list_pets
    side_effects: read
    description: The pets that can still be adopted.
    input_schema: {type: object, properties: {}}
  - name: get_pet
    side_effects: read
    description: One pet by id, with the shelter's notes on it.
    input_schema:
      type: object
      properties: {pet_id: {type: string}}
      required: [pet_id]
  - name: add_note
    side_effects: write
    description: Add a note to a pet's file for the shelter manager.
    input_schema:
      type: object
      properties: {pet_id: {type: string}, text: {type: string}}
      required: [pet_id, text]
data_classes: [public]
timeout_seconds: 10
max_result_bytes: 65536
owner: shelter-manager
status: building
---
The shelter's pets, served over MCP by `shelter_server/`. No personal data: a pet's
file holds the pet, not its adopter.
