---
id: TOOL-adoptions
title: Shelter adoptions and fees
transport: stdio
server: {command: python, args: ["-m", "shelter_server", "adoptions"]}
operations:
  - name: record_adoption
    side_effects: money
    description: Record an adoption and charge its fee. Amounts are integer minor units.
    input_schema:
      type: object
      properties: {pet_id: {type: string}, adopter_name: {type: string}, adopter_email: {type: string}}
      required: [pet_id, adopter_name, adopter_email]
    fields: {adopter.name: pii, adopter.email: pii}
  - name: refund_fee
    side_effects: money
    description: Refund an adoption's fee in full.
    input_schema:
      type: object
      properties: {adoption_id: {type: string}}
      required: [adoption_id]
data_classes: [pii, financial]
timeout_seconds: 10
max_result_bytes: 65536
owner: shelter-manager
status: building
---
`record_adoption` charges a fee and `refund_fee` pays one back; the policies decide
who may do either. The adopter's name and email are tagged `pii`, so
POL-adopter-privacy masks them in what the helper sees.
