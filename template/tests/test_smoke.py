"""Catches a broken registration or startup before a release. Needs no changes per tool."""

import sys
from pathlib import Path

import pytest
from local_mcp_core import testing
from mcp import Client, StdioServerParameters

PROJECT = Path(__file__).parents[1]


@pytest.mark.anyio
async def test_tools_are_registered():
    async with testing.client(PROJECT) as client:
        assert (await client.list_tools()).tools


@pytest.mark.anyio
async def test_stdio_server_completes_initialize():
    server = StdioServerParameters(
        command=sys.executable, args=["-m", "local_mcp_core", "--stdio"], cwd=PROJECT
    )
    # "legacy" is the era that starts with `initialize`.
    async with Client(server, mode="legacy") as client:
        assert client.protocol_version
