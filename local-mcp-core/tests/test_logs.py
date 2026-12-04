"""The log of a served process, seen from outside: files in `logs/` and stderr."""

import os
import re
import socket
import subprocess
import sys
import time

import anyio
import pytest
from mcp import Client, StdioServerParameters
from mcp.client.stdio import stdio_client
from test_entry_point import wait_for_port

ERAS = ["legacy", "2026-07-28"]
NEGOTIATED = {"legacy": "2025-11-25", "2026-07-28": "2026-07-28"}

TOOLS = """\
import logging

from local_mcp_core import settings

log = logging.getLogger("sample")


def register(mcp):
    log.debug("debug while registering")

    @mcp.tool()
    def echo(text: str) -> str:
        log.info("info from tool")
        log.warning("warning from tool")
        return text.upper()

    @mcp.tool()
    def boom() -> str:
        raise ValueError("kaboom")

    @mcp.tool()
    def leak() -> str:
        log.info("settings are %s", dict(settings()))
        log.debug("GET /x?api_key=QUERY-SECRET&page=2")
        log.warning("headers {'Authorization': 'Bearer HEADER-SECRET'}")
        raise ValueError(f"rejected {settings()['api_key']}")
"""


@pytest.fixture
def app(project):
    (project / "sample_tools.py").write_text(TOOLS, encoding="utf-8")
    return project


def override(project, text):
    (project / ".dev" / "config").mkdir(parents=True, exist_ok=True)
    (project / ".dev" / "config" / "config.toml").write_text(text, encoding="utf-8")


def serve(project, *calls, mode="legacy"):
    """Run a stdio server through the calls; return what it wrote to stderr."""
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "local_mcp_core"],
        env={"PYTHONPATH": str(project)},
        cwd=str(project),
    )

    async def session(errlog):
        async with Client(stdio_client(server, errlog=errlog), mode=mode) as client:
            for tool, arguments in calls:
                await client.call_tool(tool, arguments)

    errors = project / "stderr.txt"
    with errors.open("w") as errlog:
        anyio.run(session, errlog)
    return errors.read_text(errors="replace")


def log_files(project):
    return sorted((project / ".dev" / "logs").iterdir())


def the_log(project):
    [path] = log_files(project)
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("mode", ERAS)
def test_each_process_logs_its_life_and_tool_calls(app, mode):
    errors = serve(app, ("echo", {"text": "private-argument"}), ("boom", {}), mode=mode)

    [path] = log_files(app)
    named = re.fullmatch(r"\d{8}-\d{6}-(\d+)\.log", path.name)
    assert named, path.name
    log = path.read_text(encoding="utf-8")
    for expected in (
        "version 1.2.3",
        "mode=stdio",
        f"pid={named[1]}",
        f"protocol {NEGOTIATED[mode]}",
        "info from tool",
        "warning from tool",
        "Traceback",
        "ValueError: kaboom",
        "stopped",
    ):
        assert expected in log
    assert re.search(r"tool 'echo' ok in \d+\.\d+ s", log)
    assert re.search(r"tool 'boom' failed in \d+\.\d+ s", log)
    assert "private-argument" not in log.lower()  # neither the argument nor the result
    assert "debug while registering" not in log
    assert "warning from tool" in errors
    assert "ValueError: kaboom" in errors
    assert "info from tool" not in errors


def test_two_processes_write_two_files(app):
    serve(app)
    serve(app)

    assert len(log_files(app)) == 2


def test_debug_can_be_switched_on_and_keys_stay_masked(app):
    (app / "config.default.toml").write_text(
        '[update_source]\napi_key = "SOURCE-SECRET"\n[app]\napi_key = ""\n', encoding="utf-8"
    )
    override(app, '[core]\nlog_level = "debug"\n[app]\napi_key = "APP-SECRET"\n')

    errors = serve(app, ("leak", {}))

    log = the_log(app)
    assert "debug while registering" in log
    assert "page=2" in log
    for written in (log, errors):
        assert "***" in written
        for secret in ("SOURCE-SECRET", "APP-SECRET", "QUERY-SECRET", "HEADER-SECRET"):
            assert secret not in written


def test_a_bad_override_is_warned_about_and_does_not_block(app):
    override(app, '[core]\nlog_level = "loud"\nnonsense = 1\n')

    errors = serve(app, ("echo", {"text": "a"}))

    log = the_log(app)
    for expected in ("log_level", "core.nonsense", "tool 'echo' ok"):
        assert expected in log
    assert "core.nonsense" in errors


def test_a_failed_start_leaves_its_traceback_in_the_log(app):
    (app / "sample_tools.py").write_text(
        "def register(mcp):\n    raise RuntimeError('cannot register')\n", encoding="utf-8"
    )

    command = [sys.executable, "-m", "local_mcp_core"]
    done = subprocess.run(command, check=False, stdin=subprocess.DEVNULL, capture_output=True)

    assert done.returncode == 1
    assert done.stdout == b""
    assert b"RuntimeError: cannot register" in done.stderr
    assert "RuntimeError: cannot register" in the_log(app)


def test_a_log_file_rotates(app):
    override(app, "[core]\nlog_max_bytes = 300\n")

    serve(app, *[("echo", {"text": "a"})] * 10)

    names = [path.name for path in log_files(app)]
    stem = min(names, key=len)
    assert names == [stem, f"{stem}.1", f"{stem}.2", f"{stem}.3"]


def test_http_uses_the_users_port_and_logs_both_eras(app):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    (app / "config.default.toml").write_text("[core]\nhttp_port = 1\n", encoding="utf-8")
    override(app, f"[core]\nhttp_port = {port}\n")

    async def call(mode):
        async with Client(f"http://127.0.0.1:{port}/mcp", mode=mode) as client:
            await client.call_tool("echo", {"text": "private-argument"})

    with (app / "output.txt").open("wb") as output:
        process = subprocess.Popen(
            [sys.executable, "-m", "local_mcp_core", "--http"], stdout=output, stderr=output
        )
        try:
            wait_for_port(port, process)
            for mode in ERAS:
                anyio.run(call, mode)
        finally:
            process.kill()
            process.wait()

    log = the_log(app)
    assert "mode=http" in log
    for mode in ERAS:
        assert f"protocol {NEGOTIATED[mode]}" in log
    assert log.count("tool 'echo' ok") == 2
    assert "private-argument" not in log.lower()


def seed(project, name, days_old=0, size=1):
    path = project / ".dev" / "logs" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    then = time.time() - days_old * 86400
    os.utime(path, (then, then))
    return path


def test_start_removes_old_logs_but_not_one_in_use(app):
    expired = seed(app, "expired.log", days_old=15)
    backup = seed(app, "expired.log.1", days_old=15)
    recent = seed(app, "recent.log", days_old=13)
    in_use = seed(app, "in-use.log", days_old=30)

    with in_use.open("a"):
        serve(app)

    assert not expired.exists()
    assert not backup.exists()
    assert recent.exists()
    assert in_use.exists()


def test_start_removes_the_oldest_logs_above_the_total_size(app):
    override(app, "[core]\nlog_total_max_bytes = 25000\n")
    oldest = seed(app, "oldest.log", days_old=3, size=10000)
    middle = seed(app, "middle.log", days_old=2, size=10000)
    newest = seed(app, "newest.log", days_old=1, size=10000)

    serve(app)

    assert not oldest.exists()
    assert middle.exists()
    assert newest.exists()
