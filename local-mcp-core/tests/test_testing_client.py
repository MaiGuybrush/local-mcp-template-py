import pytest

from local_mcp_core import testing

ERAS = ["legacy", "2026-07-28"]


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ERAS)
async def test_in_memory_client_calls_tools_registered_by_configured_hook(project, mode):
    async with testing.client(mode=mode) as client:
        tools = (await client.list_tools()).tools
        result = await client.call_tool("hello", {"name": "dev"})

    assert [tool.name for tool in tools] == ["hello"]  # unlisted_tools.py is not scanned
    assert result.content[0].text == "hello dev"
    assert not result.is_error
