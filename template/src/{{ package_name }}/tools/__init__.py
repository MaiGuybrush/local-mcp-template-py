"""The tools of this server. Nothing is discovered automatically: add each tool here."""

from .hello import hello


def register(mcp):
    mcp.add_tool(hello)
