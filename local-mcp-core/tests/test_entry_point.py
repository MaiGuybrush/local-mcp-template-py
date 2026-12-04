"""The `local-mcp` entry point, run as a subprocess."""

import json
import socket
import subprocess
import sys
import time

import anyio
import pytest
from mcp import Client, StdioServerParameters

ERAS = ["legacy", "2026-07-28"]
COMMAND = [sys.executable, "-m", "local_mcp_core"]


async def say_hello(client: Client):
    async with client:
        tools = (await client.list_tools()).tools
        result = await client.call_tool("hello", {"name": "dev"})
    assert [tool.name for tool in tools] == ["hello"]
    assert result.content[0].text == "hello dev"


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ERAS)
async def test_stdio_serves_hello(project, mode):
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "local_mcp_core", "--stdio"],
        env={"PYTHONPATH": str(project)},
        cwd=str(project),
    )
    await say_hello(Client(server, mode=mode))


@pytest.mark.parametrize("args", [[], ["--stdio"]])
def test_stdout_carries_only_mcp_messages(project, args):
    def request(id, method, **params):
        return json.dumps({"jsonrpc": "2.0", "id": id, "method": method, "params": params})

    process = subprocess.Popen(
        COMMAND + args,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
    )
    try:
        initialize = request(
            1,
            "initialize",
            protocolVersion="2025-11-25",
            capabilities={},
            clientInfo={"name": "raw", "version": "0"},
        )
        initialized = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
        process.stdin.write(f"{initialize}\n{initialized}\n")
        process.stdin.write(request(2, "tools/call", name="hello", arguments={}) + "\n")
        process.stdin.flush()
        replies = [process.stdout.readline(), process.stdout.readline()]
        rest, errors = process.communicate(timeout=20)  # closes stdin
    finally:
        process.kill()

    lines = replies + rest.splitlines()
    assert [json.loads(line)["id"] for line in lines] == [1, 2], lines
    assert json.loads(lines[0])["result"]["serverInfo"] == {
        "name": "Sample Server",
        "version": "1.2.3",
    }
    assert process.returncode == 0, errors
    for noise in ("at import", "in register", "noise in tool", "unterminated noise"):
        assert noise in errors


def wait_for_port(port, process):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        assert process.poll() is None, "server exited before listening"
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
            return
        except OSError:
            time.sleep(0.05)
    pytest.fail("server did not listen in time")


def test_http_serves_hello_to_both_eras_on_configured_port(project, port, tmp_path):
    out, err = tmp_path / "stdout.txt", tmp_path / "stderr.txt"
    with out.open("wb") as stdout, err.open("wb") as stderr:
        process = subprocess.Popen(COMMAND + ["--http"], stdout=stdout, stderr=stderr)
        try:
            wait_for_port(port, process)
            for mode in ERAS:
                anyio.run(say_hello, Client(f"http://127.0.0.1:{port}/mcp", mode=mode))
        finally:
            process.kill()
            process.wait()

    assert out.read_bytes() == b""
    assert b"noise in tool" in err.read_bytes()


def test_self_check_loads_the_server_and_exits_without_writing_data(project):
    # Fails by timeout if it serves: stdin stays open, so a server would never exit.
    process = subprocess.Popen(
        COMMAND + ["--self-check"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        process.wait(timeout=60)
        out, err = process.stdout.read(), process.stderr.read()
    finally:
        process.kill()
    assert (process.returncode, out) == (0, b""), err
    assert b"noise in register" in err
    assert not (project / ".dev" / "data").exists()


def test_self_check_fails_when_the_server_cannot_load(project):
    (project / "config.default.toml").write_text("not toml", encoding="utf-8")
    command = COMMAND + ["--self-check"]
    result = subprocess.run(command, check=False, capture_output=True, timeout=60)
    assert result.returncode == 1
    assert b"TOMLDecodeError" in result.stderr
