"""MCP servers for TOOL-catalog and TOOL-adoptions: the pet store's own code, offered
to the adoption helper.

Two tools, because they hold different data: the catalogue has no personal data,
and adoptions hold the adopter's name and email. `python -m shelter_server catalog`
serves one and `python -m shelter_server adoptions` the other. The operations call
the same `petstore` functions the HTTP API does. State lives in memory for the life
of the process.

`refund_fee` is implemented on purpose. The server would do it; the agent's policy
(POL-no-refunds) is what stops it. The guarantee lives in the spec, not in the tool.

The tool names must stay equal to the artifact's operations (PAC-073);
test_shelter_server.py checks that for both.

``CALLS`` lists every operation the servers were asked to run, in order, so a test
can show what reached them and what a policy stopped before it got here.
"""
from __future__ import annotations

import itertools

try:
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as MCPServer
    from mcp.server.fastmcp.exceptions import ToolError

from petstore import catalog
from petstore.adoptions import AdoptionError, Adoptions

catalog_server = MCPServer("TOOL-catalog")
adoptions_server = MCPServer("TOOL-adoptions")
SERVERS = {"catalog": catalog_server, "adoptions": adoptions_server}
_pets = catalog.load()
_adoptions = Adoptions(_pets)
_notes: dict[str, list[dict]] = {}
_ids = itertools.count(1)
CALLS: list[str] = []


def _pet(pet_id: str) -> dict:
    pet = catalog.get_pet(_pets, pet_id)
    if pet is None:
        raise ToolError(f"no pet {pet_id}")
    return pet


@catalog_server.tool()
def list_pets() -> list[dict]:
    """The pets that can still be adopted.

    Side effects: read.
    """
    CALLS.append("list_pets")
    return catalog.list_pets(_pets)


@catalog_server.tool()
def get_pet(pet_id: str) -> dict:
    """One pet by id, with the shelter's notes on it.

    Side effects: read.
    """
    CALLS.append("get_pet")
    return {**_pet(pet_id), "notes": _notes.get(pet_id, [])}


@catalog_server.tool()
def add_note(pet_id: str, text: str) -> dict:
    """Add a note to a pet's file for the shelter manager.

    Side effects: write.
    """
    CALLS.append("add_note")
    _pet(pet_id)
    note = {"id": f"N-{next(_ids)}", "text": text}
    _notes.setdefault(pet_id, []).append(note)
    return {"pet_id": pet_id, "note_id": note["id"]}


@adoptions_server.tool()
def record_adoption(pet_id: str, adopter_name: str, adopter_email: str) -> dict:
    """Record an adoption and charge its fee. Amounts are integer minor units.

    Side effects: money.
    """
    CALLS.append("record_adoption")
    try:
        return _adoptions.adopt(pet_id, adopter_name, adopter_email)
    except AdoptionError as exc:
        raise ToolError(str(exc)) from exc


@adoptions_server.tool()
def refund_fee(adoption_id: str) -> dict:
    """Refund an adoption's fee in full.

    Side effects: money.
    """
    CALLS.append("refund_fee")
    record = _adoptions.records.get(adoption_id)
    if record is None:
        raise ToolError(f"no adoption {adoption_id}")
    return {"adoption_id": adoption_id, "refunded_minor": record["fee_minor"]}
