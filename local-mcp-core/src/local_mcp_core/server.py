"""Build the MCP server of a generated project from its pyproject.toml."""

import contextlib
import logging
import pkgutil
import sys
import time
import tomllib
from pathlib import Path

from mcp.server import MCPServer
from mcp_types.version import MODERN_PROTOCOL_VERSIONS

from . import config, logs
from .config import find_project

log = logging.getLogger(__name__)


def _observer():
    """Middleware that logs each negotiated protocol version once, and every tool call."""
    versions = set()

    async def observe(ctx, call_next):
        started = time.perf_counter()
        ok = False
        try:
            result = await call_next(ctx)
            version = None
            # The handshake era negotiates in `initialize`; later eras name it on each request.
            if ctx.method == "initialize":
                version = result["protocolVersion"]
            elif ctx.protocol_version in MODERN_PROTOCOL_VERSIONS:
                version = ctx.protocol_version
            if version and version not in versions:
                versions.add(version)
                log.info("protocol %s", version)
            ok = not (result or {}).get("isError")
            return result
        finally:
            # Name, duration and outcome only: never the arguments or the result.
            if ctx.method == "tools/call":
                name = (ctx.params or {}).get("name")
                elapsed = time.perf_counter() - started
                log.info("tool %r %s in %.3f s", name, "ok" if ok else "failed", elapsed)

    return observe


def build_server(project_dir: Path | None = None) -> MCPServer:
    """Create the server and let the hook named in `[tool.local-mcp] register` add the tools."""
    project_dir = project_dir or find_project()
    logs.apply(config.use(project_dir))
    pyproject = tomllib.loads((project_dir / "pyproject.toml").read_text(encoding="utf-8"))
    table = pyproject["tool"]["local-mcp"]
    name = table.get("display-name", pyproject["project"]["name"])
    version = pyproject["project"]["version"]
    log.info("loading %s version %s", name, version)
    mcp = MCPServer(name, version=version, middleware=[_observer()])
    # stdout belongs to the MCP wire: whatever the project prints while loading goes to stderr.
    with contextlib.redirect_stdout(sys.stderr):
        pkgutil.resolve_name(table["register"])(mcp)
    return mcp
