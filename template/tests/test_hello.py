import pytest
from local_mcp_core import testing


@pytest.mark.anyio
async def test_hello():
    async with testing.client() as client:
        result = await client.call_tool("hello", {"name": "dev"})

    assert result.content[0].text == "Hello, dev!"
