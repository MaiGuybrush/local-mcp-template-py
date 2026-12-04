"""Build the MCP server of a generated project from its pyproject.toml."""

import contextlib
import pkgutil
import sys
import tomllib
from pathlib import Path

from mcp.server import MCPServer


def find_project() -> Path:
    """The nearest directory, from the cwd upwards, that holds a pyproject.toml."""
    for directory in (Path.cwd(), *Path.cwd().parents):
        if (directory / "pyproject.toml").is_file():
            return directory
    raise FileNotFoundError(f"no pyproject.toml in {Path.cwd()} or any parent directory")


def build_server(project_dir: Path | None = None) -> MCPServer:
    """Create the server and let the hook named in `[tool.local-mcp] register` add the tools."""
    project_dir = project_dir or find_project()
    pyproject = tomllib.loads((project_dir / "pyproject.toml").read_text(encoding="utf-8"))
    settings = pyproject["tool"]["local-mcp"]
    mcp = MCPServer(
        settings.get("display-name", pyproject["project"]["name"]),
        version=pyproject["project"]["version"],
    )
    # stdout belongs to the MCP wire: whatever the project prints while loading goes to stderr.
    with contextlib.redirect_stdout(sys.stderr):
        pkgutil.resolve_name(settings["register"])(mcp)
    return mcp
