"""Each server exposes exactly the operations its TOOL- artifact declares (PAC-073)."""
import asyncio

import pytest

pytest.importorskip("mcp")

from shelter_server.server import SERVERS

DECLARED = {"catalog": ["add_note", "get_pet", "list_pets"],
            "adoptions": ["record_adoption", "refund_fee"]}


@pytest.mark.parametrize("name", sorted(DECLARED))
def test_tools_match_the_artifact(name):
    tools = asyncio.run(SERVERS[name].list_tools())
    assert sorted(t.name for t in tools) == DECLARED[name]
