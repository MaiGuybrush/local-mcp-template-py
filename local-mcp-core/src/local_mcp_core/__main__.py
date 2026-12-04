"""The server entry point: `local-mcp` / `python -m local_mcp_core`."""

import argparse
import io
import sys

import uvicorn

from . import config, logs
from .server import build_server, find_project
from .stdio import run_stdio

HOST = "127.0.0.1"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="local-mcp")
    transport = parser.add_mutually_exclusive_group()
    transport.add_argument("--stdio", action="store_true", help="serve over stdio (default)")
    transport.add_argument("--http", action="store_true", help="serve Streamable HTTP on localhost")
    transport.add_argument(
        "--self-check", action="store_true", help="load the server, then exit without serving"
    )
    args = parser.parse_args(argv)
    project_dir = find_project()
    mode = "self-check" if args.self_check else "http" if args.http else "stdio"
    with logs.session(project_dir, mode):
        if args.self_check:
            # Dependencies, settings and tools. Never mark_ready(): nothing may write `data`.
            build_server(project_dir)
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
    run_stdio(mcp)


def serve_http(project_dir):
    sys.stdout = sys.stderr
    app = build_server(project_dir).streamable_http_app(host=HOST)
    port = config.current()["core"]["http_port"]
    config.mark_ready()
    # Not MCPServer.run(): uvicorn's default logging writes its access log to stdout.
    uvicorn.run(app, host=HOST, port=port, log_config=None)


if __name__ == "__main__":
    main()
