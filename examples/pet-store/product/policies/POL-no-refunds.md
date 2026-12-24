---
id: POL-no-refunds
title: The helper never refunds a fee
effect: deny
match: {tool: TOOL-adoptions, operation: refund_fee}
references: [CON-fees-in-minor-units]
rationale: A refund is the manager's decision, always.
---
No condition: this denial applies to every call, and no other policy can outrank a deny.
