"""The server entry point: `local-mcp` / `python -m local_mcp_core`."""

import argparse
import contextlib
import io
import logging
import sys

import uvicorn

from . import config, localhost, logs, update
from .server import build_server
from .stdio import exit_now, run_stdio


def main(argv: list[str] | None = None) -> None:
    modes = {
        "stdio": (serve_stdio, "serve over stdio (default)"),
        "http": (serve_http, "serve Streamable HTTP on localhost"),
        # Dependencies, settings and tools. Never mark_ready(): nothing may write `data`.
        "self-check": (build_server, "load the server, then exit without serving"),
        # Run by an older, updating version before it activates this one.
        "check-update-source": (update.query_own_source, argparse.SUPPRESS),
    }
    parser = argparse.ArgumentParser(prog="local-mcp")
    transport = parser.add_mutually_exclusive_group()
    for mode, (_, text) in modes.items():
        transport.add_argument(
            f"--{mode}", dest="mode", action="store_const", const=mode, help=text
        )
    parser.set_defaults(mode="stdio")
    mode = parser.parse_args(argv).mode
    project_dir = config.find_project()
    with logs.session(project_dir, mode):
        modes[mode][0](project_dir)


def serve_stdio(project_dir):
    # While serving, the SDK points fd 1 at stderr and restores it afterwards. Text still
    # buffered from a tool's print() would then be flushed onto the wire, so don't buffer.
    sys.stdout = io.TextIOWrapper(
        io.FileIO(1, "w", closefd=False),
        encoding="utf-8",
        errors="backslashreplace",
        write_through=True,
    )
    mcp = build_server(project_dir)
    config.mark_ready()
    run_stdio(mcp, on_serving=update.start)


def serve_http(project_dir):
    sys.stdout = sys.stderr
    app = localhost.app(build_server(project_dir))
    port = config.current()["core"]["http_port"]
    with localhost.bind(port) as sock:
        config.mark_ready()  # after the bind: losing the port never counts as ready
        update.start()
        logging.getLogger(__package__).info("serving http://%s:%d/mcp", localhost.HOST, port)
        # Not MCPServer.run(): uvicorn's default logging writes its access log to stdout.
        # The timeout: a client's open stream would keep the server from ever shutting down.
        settings = uvicorn.Config(app, log_config=None, timeout_graceful_shutdown=2)
        server = uvicorn.Server(settings)
        restart = update.restart_when_idle(server)
        with contextlib.suppress(KeyboardInterrupt):
            server.run(sockets=[sock])
    if restart.is_set():
        exit_now(localhost.RESTART_EXIT)


if __name__ == "__main__":
    main()
