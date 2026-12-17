---
id: NFR-gateway-not-bypassable-by-claim
title: The gateway never claims to govern what does not pass through it
category: security
threshold: Documentation and startup output state that only calls routed through the gateway are governed. The deployment guide keeps tool servers, their credentials and .keelspec/ out of the governed agent's reach, and a test shows an agent in that layout cannot call a tool or sign an approval directly.
---
A proxy governs only the traffic it sees. An agent with its own route to a tool server,
or with write access to the approvals directory, is not governed, and saying otherwise
would be the most damaging false claim KeelSpec could make.
