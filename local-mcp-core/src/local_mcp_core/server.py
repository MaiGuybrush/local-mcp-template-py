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

# Open as long as a client is connected, or only keeping the connection alive: not use.
_NOT_USE = ("subscriptions/listen", "ping")
# ponytail: one server per process, so its activity is module state.
_in_progress = 0
_idle_since = time.monotonic()


def idle_seconds() -> float:
    """For how long no request has been in progress. HTTP requests would not tell: a connected
    client keeps one open."""
    return 0 if _in_progress else time.monotonic() - _idle_since


def _observer():
    """Middleware that logs each negotiated protocol version once and every tool call, and
    keeps track of `idle_seconds()`."""
    versions = set()

    async def observe(ctx, call_next):
        global _in_progress, _idle_since
        started = time.perf_counter()
        ok = False
        used = ctx.method not in _NOT_USE
        _in_progress += used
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
            if used:
                _in_progress -= 1
                _idle_since = time.monotonic()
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
