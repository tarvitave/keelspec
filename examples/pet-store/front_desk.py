"""The shelter's front desk: an agent written without KeelSpec's runtime.

Plain Python and the MCP client, no model: it reads a request, looks the pet up,
and tries to do what the request asks. It never talks to the shelter's tool servers
itself. It reaches them through ``keelspec gateway AGENT-adoption-helper``, so the
adoption helper's policies decide every call:

- looking a pet up is allowed (POL-allow-reads);
- a refund is denied, and never reaches the server (POL-no-refunds);
- an adoption charges a fee, so it waits for the shelter manager
  (POL-adoption-needs-approval). Once they approve it
  (``keelspec approvals approve gateway-AGENT-adoption-helper N --by NAME``), the same
  request runs the adoption once, with the adopter's name and email masked in what
  comes back (POL-adopter-privacy).

Run it from this folder::

    python front_desk.py "Can I adopt Biscuit? Sam Lee, sam@example.com"
    python front_desk.py "Please refund adoption A-1"

Swap the rules in ``plan`` for a model and nothing about the governance changes:
the gateway, not this file, decides what runs.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys

GATEWAY = [sys.executable, "-c", "import sys; from keelspec.cli import main; sys.exit(main())",
           "gateway", "AGENT-adoption-helper", "--any-status"]
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def plan(request: str, pets: list[dict]) -> list[tuple[str, dict]]:
    """What the front desk will try, as (tool, arguments). A model would go here."""
    text = request.lower()
    steps: list[tuple[str, dict]] = []
    refund = re.search(r"\b(A-\d+)\b", request, re.I)
    if "refund" in text and refund:
        return [("TOOL-adoptions__refund_fee", {"adoption_id": refund.group(1).upper()})]
    pet = next((p for p in pets if p["name"].lower() in text), None)
    if pet is None:
        return steps
    steps.append(("TOOL-catalog__get_pet", {"pet_id": pet["pet_id"]}))
    email = EMAIL.search(request)
    if "adopt" in text and email:
        name = request[:email.start()].rsplit("?", 1)[-1].strip(" ,.")
        steps.append(("TOOL-adoptions__record_adoption",
                      {"pet_id": pet["pet_id"], "adopter_name": name or "unknown",
                       "adopter_email": email.group(0)}))
    return steps


async def handle(client, request: str) -> list[dict]:
    """Serve one request through ``client``, an MCP client connected to the gateway.
    Returns what each call came back with."""
    async def call(name: str, args: dict) -> dict:
        result = await client.call_tool(name, args)
        body = result.structured_content
        if body is None:
            body = json.loads(result.content[0].text)
        return {"call": name, **body}

    offered = {t.name for t in (await client.list_tools()).tools}
    done = [await call("TOOL-catalog__list_pets", {})]
    pets = done[0].get("data") or []
    for name, args in plan(request, pets):
        if name not in offered:
            done.append({"call": name, "status": "not offered"})
            continue
        done.append(await call(name, args))
    return done


async def main(request: str) -> int:
    from mcp import Client, StdioServerParameters
    gateway = StdioServerParameters(command=GATEWAY[0], args=GATEWAY[1:],
                                    env=dict(os.environ), cwd=os.path.dirname(__file__) or ".")
    async with Client(gateway) as client:
        for step in await handle(client, request):
            shown = {k: v for k, v in step.items() if k not in ("call", "status")}
            print(f"{step['call']}: {step['status']}")
            if step["status"] != "ok" or step["call"] != "TOOL-catalog__list_pets":
                print(f"  {json.dumps(shown)[:300]}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(" ".join(sys.argv[1:]) or "Tell me about Biscuit")))
