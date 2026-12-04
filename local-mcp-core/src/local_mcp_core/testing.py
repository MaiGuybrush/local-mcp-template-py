"""Helpers for a generated project's own tests."""

from pathlib import Path

from mcp import Client

from .config import mark_ready
from .server import build_server


def client(project_dir: Path | None = None, **client_options) -> Client:
    """An MCP client connected to the project's server over the in-memory transport.

    `async with client() as c: await c.call_tool("hello", {})`.
    Options are passed to `mcp.Client`, e.g. `mode="legacy"`.
    """
    server = build_server(project_dir)
    mark_ready()
    return Client(server, **client_options)
