"""Serve over stdio, and be gone shortly after the client closes stdin.

stdin EOF is the only graceful shutdown signal, and a client may kill the tree 300 ms later. A
running sync tool would keep the process alive until it returns, so exit under its feet. Even
an idle interpreter needs too long to finalize this many modules, so never finalize: nothing
after run_stdio() runs, and neither do atexit hooks (logging handlers are flushed here).
"""

import logging
import os
import sys
import threading
from collections.abc import Callable
from typing import NoReturn

import anyio
from mcp.server import MCPServer
from mcp.server.stdio import stdio_server

from . import logs

# Seconds for the server to wind down after EOF. The launcher still needs to exit afterwards.
EOF_GRACE = 0.1


def exit_now(code: int = 0) -> NoReturn:
    """Exit without finalizing: whatever is still running cannot hold the process back."""
    logs.log.info("stopped")  # logs.session() never gets to say it
    logging.shutdown()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)


class _ExitOnEof:
    """The transport's read stream, arming the exit timer when it runs out."""

    def __init__(self, stream):
        self._stream = stream

    def __getattr__(self, name):
        return getattr(self._stream, name)

    async def __aenter__(self):
        await self._stream.__aenter__()
        return self

    async def __aexit__(self, *exc_info):
        return await self._stream.__aexit__(*exc_info)

    def __aiter__(self):
        return self

    async def __anext__(self):
        try:
            return await self._stream.__anext__()
        except StopAsyncIteration:
            timer = threading.Timer(EOF_GRACE, exit_now)
            timer.daemon = True
            timer.start()
            raise


async def _serve(mcp: MCPServer, on_serving: Callable[[], None]) -> None:
    # What MCPServer.run() does, which offers no way to see the EOF.
    async with stdio_server() as (read_stream, write_stream):
        on_serving()  # only now is fd 1 off the wire for whatever else runs in this process
        server = mcp._lowlevel_server
        options = server.create_initialization_options()
        await server.run(_ExitOnEof(read_stream), write_stream, options)


def run_stdio(mcp: MCPServer, on_serving: Callable[[], None] = lambda: None) -> NoReturn:
    anyio.run(_serve, mcp, on_serving)
    exit_now()
