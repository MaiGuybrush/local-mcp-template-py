"""Helpers for a generated project's own tests."""

from pathlib import Path

from mcp import Client

from .server import build_server


def client(project_dir: Path | None = None, **client_options) -> Client:
    """An MCP client connected to the project's server over the in-memory transport.

    `async with client() as c: await c.call_tool("hello", {})`.
    Options are passed to `mcp.Client`, e.g. `mode="legacy"`.
    """
    return Client(build_server(project_dir), **client_options)
