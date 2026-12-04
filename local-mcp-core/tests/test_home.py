"""Where `config`, `data` and `logs` live, and when `data_dir()` may be used."""

import json
import sys
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters

from local_mcp_core import testing

TOOLS = """\
import json

from local_mcp_core import data_dir, settings


def register(mcp):
    try:
        data_dir()
        while_loading = "allowed"
    except RuntimeError:
        while_loading = "refused"

    @mcp.tool()
    def where() -> str:
        directory = data_dir()
        (directory / "written-by-tool").write_text("x")
        return json.dumps(
            {"while_loading": while_loading, "data": str(directory), "who": settings()["who"]}
        )
"""


@pytest.fixture
def app(project):
    (project / "sample_tools.py").write_text(TOOLS, encoding="utf-8")
    (project / "config.default.toml").write_text('[app]\nwho = "default"\n', encoding="utf-8")
    return project


def override(home, who):
    (home / "config").mkdir(parents=True)
    (home / "config" / "config.toml").write_text(f'[app]\nwho = "{who}"\n', encoding="utf-8")


def files(directory):
    return {path.name: path.read_bytes() for path in directory.rglob("*") if path.is_file()}


async def where(client):
    async with client:
        result = await client.call_tool("where", {})
    assert not result.is_error, result.content[0].text
    answer = json.loads(result.content[0].text)
    answer["data"] = Path(answer["data"])
    return answer


@pytest.mark.anyio
async def test_from_source_everything_lives_in_dot_dev(app):
    answer = await where(testing.client())

    assert answer == {"while_loading": "refused", "data": app / ".dev" / "data", "who": "default"}
    assert not (app / ".dev" / "config").exists()  # the program never writes config


@pytest.mark.anyio
async def test_local_mcp_home_wins_and_config_is_left_alone(app, monkeypatch, tmp_path):
    home = tmp_path / "elsewhere"
    override(home, "env home")
    override(app / ".dev", "dot dev")
    monkeypatch.setenv("LOCAL_MCP_HOME", str(home))
    before = files(home / "config")

    answer = await where(testing.client())

    assert (answer["data"], answer["who"]) == (home / "data", "env home")
    assert files(home / "config") == before
    assert not (app / ".dev" / "data").exists()


@pytest.mark.anyio
async def test_installed_version_uses_the_install_root_whatever_the_cwd(app, monkeypatch, tmp_path):
    root = tmp_path / "install"
    version = root / "versions" / "1.2.3"
    version.mkdir(parents=True)
    for name in ("pyproject.toml", "config.default.toml"):
        (version / name).write_bytes((app / name).read_bytes())
    override(root, "installed")
    monkeypatch.setattr(sys, "prefix", str(version / "runtime"))

    answer = await where(testing.client())

    assert (answer["data"], answer["who"]) == (root / "data", "installed")


@pytest.mark.anyio
async def test_a_served_process_is_ready(app):
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "local_mcp_core"],
        env={"PYTHONPATH": str(app), "LOCAL_MCP_HOME": str(app / "home")},
        cwd=str(app),
    )

    answer = await where(Client(server))

    assert (answer["while_loading"], answer["data"]) == ("refused", app / "home" / "data")
