import json
import socket
import subprocess
import time
import zipfile

import anyio
import pytest
from mcp import Client

from local_mcp_core.build import embeddable_zip

ERAS = ["legacy", "2026-07-28"]


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ERAS)
async def test_launcher_serves_the_version_package_over_stdio(install, mode):
    install.add_version("1.0.0")
    async with install.stdio_client(mode) as client:
        assert (await client.call_tool("hello", {"name": "user"})).content[0].text == "hello user"
        assert (await client.call_tool("uses_pywin32", {})).structured_content == {"result": True}
    # Installed mode: home is the install root, and nothing lands in the client's cwd.
    assert list((install.root / "logs").glob("*.log"))
    assert list(install.cwd.iterdir()) == [install.cwd / "pyproject.toml"]


@pytest.mark.anyio
async def test_launcher_runs_the_newest_usable_version(install):
    install.add_version("0.9.0")
    install.add_version("0.10.0")  # newer than 0.9.0 as numbers, older as text
    versions = install.root / "versions"
    (install.add_version("0.11.0") / "runtime" / "python.exe").unlink()  # half cleaned up
    install.add_version("0.12.0").rename(versions / "0.12.0.partial")  # unfinished
    async with install.stdio_client() as client:
        assert client.server_info.version == "0.10.0"


def test_launcher_without_any_version_says_so_on_stderr(install):
    process = install.popen(stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    out, err = process.communicate(timeout=20)
    assert (process.returncode, out) == (1, "")
    assert "installer" in err


def test_launcher_passes_http_through(install, tmp_path):
    install.add_version("1.0.0")
    with (tmp_path / "stdout.txt").open("wb") as out:
        process = install.popen("--http", stdout=out, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 20
        while True:
            try:
                socket.create_connection(("127.0.0.1", install.port), timeout=1).close()
                break
            except OSError:
                assert process.poll() is None and time.monotonic() < deadline
                time.sleep(0.05)

        async def call():
            async with Client(f"http://127.0.0.1:{install.port}/mcp") as client:
                return (await client.call_tool("hello", {})).content[0].text

        assert anyio.run(call) == "hello world"
        install.kill_tree(process)
    assert (tmp_path / "stdout.txt").read_bytes() == b""


def test_a_busy_http_port_reaches_the_caller_as_its_own_exit_code(install):
    install.add_version("1.0.0")
    with socket.socket() as occupant:
        occupant.bind(("127.0.0.1", install.port))
        occupant.listen()
        process = install.popen("--http", stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        out, err = process.communicate(timeout=20)
    assert (process.returncode, out) == (10, b""), err


@pytest.mark.parametrize("busy", [False, True], ids=["idle", "while-a-tool-runs"])
def test_whole_chain_exits_within_300ms_of_stdin_eof(install, busy):
    install.add_version("1.0.0")
    process = install.popen(stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def send(**message):
        process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")
        process.stdin.flush()

    client = {"protocolVersion": "2025-11-25", "capabilities": {}}
    client["clientInfo"] = {"name": "raw", "version": "0"}
    send(id=1, method="initialize", params=client)
    assert json.loads(process.stdout.readline())["id"] == 1
    send(method="notifications/initialized")
    if busy:
        send(id=2, method="tools/call", params={"name": "slow", "arguments": {}})
        while b"slow started" not in (line := process.stderr.readline()):
            assert line, "server exited before the tool ran"

    closed = time.monotonic()
    process.stdin.close()
    # EOF on stdout: no process of the chain still holds it.
    process.stdout.read()
    process.wait(timeout=20)
    assert time.monotonic() - closed < 0.3
    assert process.returncode == 0
    (log,) = (install.root / "logs").glob("*.log")
    assert "stopped" in log.read_text(encoding="utf-8")


def test_the_package_ships_no_self_made_exe(install):
    package = install.add_version("1.0.0")
    with zipfile.ZipFile(embeddable_zip()) as archive:
        official = {name for name in archive.namelist() if name.endswith(".exe")}
    assert {p.name for p in (install.root / "launcher").glob("*.exe")} == official
    assert {p.name for p in (package / "runtime").glob("*.exe")} == official
    # Where uv puts the script wrappers it generates (self-made, with build machine paths).
    assert not (package / "runtime" / "Lib" / "site-packages" / "bin").exists()
