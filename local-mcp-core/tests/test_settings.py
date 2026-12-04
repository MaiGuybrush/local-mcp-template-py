"""`settings()`, as a tool sees it."""

import json
import tomllib

import pytest

from local_mcp_core import config, settings, testing

TOOLS = """\
import json

from local_mcp_core import settings


def register(mcp):
    @mcp.tool()
    def app_settings() -> str:
        return json.dumps(dict(settings()))
"""

DEFAULTS = """\
[core]
http_port = 1

[update_source]
url = "default-url"

[app]
greeting = "hi"
retries = 3
tags = ["a", "b"]

[app.db]
host = "localhost"
port = 5432
"""

DEFAULT_APP = {
    "greeting": "hi",
    "retries": 3,
    "tags": ["a", "b"],
    "db": {"host": "localhost", "port": 5432},
}


@pytest.fixture
def app(project):
    (project / "sample_tools.py").write_text(TOOLS, encoding="utf-8")
    (project / "config.default.toml").write_text(DEFAULTS, encoding="utf-8")
    return project


def override(home, text, encoding="utf-8"):
    (home / "config").mkdir(parents=True, exist_ok=True)
    (home / "config" / "config.toml").write_text(text, encoding=encoding)


async def app_settings():
    async with testing.client() as client:
        result = await client.call_tool("app_settings", {})
    assert not result.is_error, result.content[0].text
    return json.loads(result.content[0].text)


@pytest.mark.anyio
async def test_without_override_settings_are_the_app_section_of_the_defaults(app):
    assert await app_settings() == DEFAULT_APP


@pytest.mark.anyio
async def test_override_merges_key_by_key_and_replaces_lists_whole(app):
    # With a BOM, as Windows editors save it.
    override(app / ".dev", '[app]\ntags = ["z"]\n[app.db]\nport = 6000\n', encoding="utf-8-sig")

    assert await app_settings() == DEFAULT_APP | {
        "tags": ["z"],
        "db": {"host": "localhost", "port": 6000},
    }


def warnings(caplog):
    return [r.getMessage() for r in caplog.records if r.name.startswith("local_mcp_core")]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "broken",
    [b'[app]\ngreeting = "yo\n', b'[app]\ngreeting = "\xff"\n'],
    ids=["bad-toml", "bad-utf8"],
)
async def test_unreadable_override_file_is_ignored_whole(app, caplog, broken):
    override(app / ".dev", "")
    (app / ".dev" / "config" / "config.toml").write_bytes(broken)

    assert await app_settings() == DEFAULT_APP
    assert ["config.toml" in message for message in warnings(caplog)] == [True]


@pytest.mark.anyio
async def test_override_values_that_do_not_fit_the_defaults_are_ignored(app, caplog):
    override(
        app / ".dev",
        '[app]\ngreeting = "yo"\nretries = "many"\ntags = "a"\ndb = 5\nunknown = 1\n',
    )

    assert await app_settings() == DEFAULT_APP | {"greeting": "yo"}
    messages = " | ".join(warnings(caplog))
    for key in ("app.retries", "app.tags", "app.db", "app.unknown"):
        assert key in messages
    assert "many" not in messages  # a value may be a secret


@pytest.mark.anyio
async def test_update_source_cannot_be_overridden(app, caplog):
    override(app / ".dev", '[update_source]\nurl = "elsewhere"\n[app]\ngreeting = "yo"\n')

    assert (await app_settings())["greeting"] == "yo"
    assert config.current()["update_source"] == {"url": "default-url"}
    assert ["update_source" in message for message in warnings(caplog)] == [True]


# Every numeric `[core]` key, so that a new one cannot be added without a range.
NUMBERS = ["http_port"]
NUMBERS += [key for key, value in config.CORE_DEFAULTS["core"].items() if type(value) is int]


@pytest.mark.parametrize("value", [-1, 10**400], ids=["negative", "huge"])
def test_core_numbers_out_of_range_fall_back_to_the_default(app, caplog, value):
    testing.client()
    defaults = config.current()["core"]
    override(app / ".dev", "[core]\n" + "".join(f"{key} = {value}\n" for key in NUMBERS))

    testing.client()

    assert config.current()["core"] == defaults
    messages = " | ".join(warnings(caplog))
    for key in NUMBERS:
        assert f"core.{key} ignored: out of range" in messages


def test_broken_default_settings_still_fail(app):
    (app / "config.default.toml").write_text("[app\n", encoding="utf-8")

    with pytest.raises(tomllib.TOMLDecodeError):
        testing.client()


@pytest.mark.anyio
async def test_settings_are_read_only(app):
    await app_settings()

    with pytest.raises(TypeError):
        settings()["greeting"] = "changed"
    settings()["db"]["port"] = 1  # a private copy
    assert settings()["db"]["port"] == 5432
