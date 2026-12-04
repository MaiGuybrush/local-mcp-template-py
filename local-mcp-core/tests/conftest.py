"""A throwaway generated project, written to a temp dir for each test."""

import socket
import sys

import pytest

PYPROJECT = """\
[project]
name = "sample-mcp"
version = "1.2.3"

[tool.local-mcp]
register = "sample_tools:register"
display-name = "Sample Server"
"""

# Prints everywhere a tool author might: none of it may reach the MCP wire.
TOOLS = """\
print("noise at import")


def register(mcp):
    print("noise in register")

    @mcp.tool()
    def hello(name: str = "world") -> str:
        print("noise in tool")
        print("unterminated noise in tool", end="")
        return f"hello {name}"
"""

# Same shape, not named in pyproject.toml: must never be picked up.
UNLISTED = """\
def register(mcp):
    @mcp.tool()
    def unlisted() -> str:
        return "unlisted"
"""


@pytest.fixture
def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def project(tmp_path, monkeypatch, port):
    (tmp_path / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    (tmp_path / "config.default.toml").write_text(f"[core]\nhttp_port = {port}\n", encoding="utf-8")
    (tmp_path / "sample_tools.py").write_text(TOOLS, encoding="utf-8")
    (tmp_path / "unlisted_tools.py").write_text(UNLISTED, encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.delenv("LOCAL_MCP_HOME", raising=False)
    monkeypatch.delitem(sys.modules, "sample_tools", raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path
