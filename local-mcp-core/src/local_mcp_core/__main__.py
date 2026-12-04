"""The server entry point: `local-mcp` / `python -m local_mcp_core`."""

import argparse
import io
import sys
import tomllib

import uvicorn

from .server import build_server, find_project
from .stdio import run_stdio

HOST = "127.0.0.1"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="local-mcp")
    transport = parser.add_mutually_exclusive_group()
    transport.add_argument("--stdio", action="store_true", help="serve over stdio (default)")
    transport.add_argument("--http", action="store_true", help="serve Streamable HTTP on localhost")
    args = parser.parse_args(argv)
    project_dir = find_project()
    if args.http:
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
    run_stdio(build_server(project_dir))


def serve_http(project_dir):
    sys.stdout = sys.stderr
    config = tomllib.loads((project_dir / "config.default.toml").read_text(encoding="utf-8"))
    app = build_server(project_dir).streamable_http_app(host=HOST)
    # Not MCPServer.run(): uvicorn's default logging writes its access log to stdout.
    uvicorn.run(app, host=HOST, port=config["core"]["http_port"], log_config=None)


if __name__ == "__main__":
    main()
