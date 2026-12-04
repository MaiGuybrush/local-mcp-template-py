"""The server entry point: `local-mcp` / `python -m local_mcp_core`."""

import argparse
import contextlib
import io
import logging
import sys

import uvicorn

from . import config, localhost, logs, update
from .server import build_server, find_project
from .stdio import exit_now, run_stdio


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="local-mcp")
    transport = parser.add_mutually_exclusive_group()
    transport.add_argument("--stdio", action="store_true", help="serve over stdio (default)")
    transport.add_argument("--http", action="store_true", help="serve Streamable HTTP on localhost")
    transport.add_argument(
        "--self-check", action="store_true", help="load the server, then exit without serving"
    )
    # Run by an older, updating version before it activates this one.
    transport.add_argument("--check-update-source", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    project_dir = find_project()
    mode = "self-check" if args.self_check else "http" if args.http else "stdio"
    if args.check_update_source:
        mode = "check-update-source"
    with logs.session(project_dir, mode):
        if args.self_check:
            # Dependencies, settings and tools. Never mark_ready(): nothing may write `data`.
            build_server(project_dir)
        elif args.check_update_source:
            update.query_own_source(project_dir)
        elif args.http:
            serve_http(project_dir)
        else:
            serve_stdio(project_dir)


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
