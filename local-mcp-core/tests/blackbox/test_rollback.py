"""A version that fails before it serves is replaced by the previous one, unnoticed."""

import ctypes
import json
import re
import socket
import subprocess
import time

import anyio
import pytest
from mcp import Client

CRASH = "broken on purpose"  # what register_crash raises


@pytest.fixture
def two_versions(install):
    """`two_versions(register)`: 1.0.0 works, the newer 1.1.0 uses `register`."""

    def add(register, **options):
        install.add_version("1.0.0")
        return install.add_version("1.1.0", register=register, **options)

    return add


def start_raw(install, *args):
    """The launcher on raw pipes, and a function that sends it one JSON-RPC message."""
    pipe = subprocess.PIPE
    process = install.popen(*args, stdin=pipe, stdout=pipe, stderr=pipe)

    def send(**message):
        process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")
        process.stdin.flush()

    return process, send


def wait_for_line(stream, text):
    while text not in (line := stream.readline()):
        assert line, f"exited without writing {text}"


@pytest.mark.anyio
async def test_a_version_that_fails_before_ready_is_replaced_at_once(install, two_versions):
    two_versions("register_crash")
    async with install.stdio_client() as client:
        assert client.server_info.version == "1.0.0"
        assert (await client.call_tool("hello", {})).content[0].text == "hello world"
    assert install.healthy("1.0.0") and not install.healthy("1.1.0")
    assert install.failures("1.1.0") == 1 and not install.bad("1.1.0")


def test_the_second_failure_marks_the_version_bad(install, two_versions):
    two_versions("register_crash")

    first = install.run()
    assert (first.returncode, first.stdout) == (0, b""), first.stderr
    assert not install.bad("1.1.0")

    assert install.run().returncode == 0
    assert install.bad("1.1.0")

    third = install.run()
    assert third.returncode == 0
    assert CRASH.encode() not in third.stderr  # not tried again
    assert install.failures("1.1.0") == 2
    logs = "".join(p.read_text(encoding="utf-8") for p in (install.root / "logs").glob("*.log"))
    assert "version 1.1.0 failed" in logs and "marked bad" in logs


def test_a_version_that_has_served_is_never_rolled_back(install, two_versions, initialize):
    two_versions("register")
    process, send = start_raw(install)
    send(**initialize)
    assert json.loads(process.stdout.readline())["id"] == 1
    assert install.healthy("1.1.0")  # written before the first request was read
    send(method="notifications/initialized")
    send(id=2, method="tools/call", params={"name": "die", "arguments": {}})
    assert process.wait(timeout=20) == 7

    install.set_register("1.1.0", "register_crash")  # now it fails while loading
    again = install.run()
    assert again.returncode == 1 and CRASH.encode() in again.stderr
    assert install.failures("1.1.0") == 0 and not install.healthy("1.0.0")


@pytest.mark.parametrize(
    ("default", "override"),
    [
        (3, None),
        (600, "[core]\nready_timeout_seconds = 3"),
        (3, '[core]\nready_timeout_seconds = "soon"'),
        (3, "not toml"),
        (3, f"[core]\nready_timeout_seconds = {10**400}"),
    ],
    ids=[
        "default-setting",
        "user-override",
        "override-of-wrong-type",
        "override-unreadable",
        "override-out-of-range",
    ],
)
def test_a_version_not_ready_in_time_is_replaced(install, two_versions, default, override):
    two_versions("register_hang", core=f"ready_timeout_seconds = {default}")
    if override:
        (install.root / "config").mkdir()
        (install.root / "config" / "config.toml").write_text(override, encoding="utf-8")
    started = time.monotonic()
    done = install.run()
    assert done.returncode == 0, done.stderr
    assert 3 <= time.monotonic() - started < 20
    assert install.healthy("1.0.0") and install.failures("1.1.0") == 1


def test_with_nothing_to_fall_back_to_a_slow_start_is_waited_for(install):
    install.add_version("1.0.0", register="register_slowly", core="ready_timeout_seconds = 1")
    done = install.run()
    assert done.returncode == 0, done.stderr
    assert install.healthy("1.0.0") and install.failures("1.0.0") == 0


def test_a_bad_version_still_runs_when_there_is_no_other(install):
    install.add_version("1.0.0", register="register_crash")
    assert [install.run().returncode for _ in range(2)] == [1, 1]
    assert install.bad("1.0.0")
    again = install.run()
    assert again.returncode == 1 and CRASH.encode() in again.stderr


@pytest.mark.parametrize("register", ["register_crash", "register_hang"])
def test_a_client_closing_during_startup_is_not_a_failure(
    install, two_versions, initialize, register
):
    two_versions(register, core="ready_timeout_seconds = 2")
    process, send = start_raw(install)
    send(**initialize)  # left unread in the pipe, as with a client that gives up waiting
    process.stdin.close()
    assert process.stdout.read() == b""
    process.wait(timeout=20)
    assert install.failures("1.1.0") == 0
    assert not install.healthy("1.0.0")  # nobody left to serve


@pytest.mark.parametrize("whole_tree", [True, False], ids=["tree", "server-first"])
def test_a_client_killing_the_tree_during_startup_is_not_a_failure(
    install, two_versions, whole_tree
):
    two_versions("register_hang")
    process, _ = start_raw(install)
    wait_for_line(process.stderr, b"then hanging")
    if whole_tree:
        install.kill_tree(process)
    else:  # a tree kill that reaches the server just before the launcher
        (log,) = (install.root / "logs").glob("*.log")
        (server,) = re.findall(r"pid=(\d+)", log.read_text(encoding="utf-8"))
        command = ["taskkill", "/F", "/PID", server, "/PID", str(process.pid)]
        subprocess.run(command, check=True, capture_output=True)
        process.wait()
    time.sleep(1)
    assert install.failures("1.1.0") == 0
    assert not install.healthy("1.0.0")


def test_a_busy_http_port_is_not_a_failure(install, two_versions):
    two_versions("register")
    with socket.socket() as occupant:
        occupant.bind(("127.0.0.1", install.port))
        occupant.listen()
        done = install.run("--http")
    assert done.returncode == 10, done.stderr
    assert install.failures("1.1.0") == 0
    assert not install.healthy("1.1.0") and not install.healthy("1.0.0")


def test_http_mode_falls_back_too(install, wait_for_port):
    install.add_version("1.0.0")
    port = install.port
    install.add_version("1.1.0", register="register_crash")
    process = install.popen("--http", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wait_for_port(port, process)
    assert install.healthy("1.0.0")  # written before listening

    async def served():
        async with Client(f"http://127.0.0.1:{port}/mcp") as client:
            return client.server_info.version

    assert anyio.run(served) == "1.0.0"
    assert install.failures("1.1.0") == 1


def set_suspended(pid: int, suspended: bool) -> None:
    """Freeze or thaw one process: what its clock sees when the computer sleeps and wakes."""
    kernel32, ntdll = ctypes.windll.kernel32, ctypes.windll.ntdll
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = ctypes.c_void_p(kernel32.OpenProcess(0x0800, False, pid))  # PROCESS_SUSPEND_RESUME
    assert handle.value, ctypes.WinError()
    try:
        change = ntdll.NtSuspendProcess if suspended else ntdll.NtResumeProcess
        assert change(handle) == 0
    finally:
        kernel32.CloseHandle(handle)


def test_time_asleep_does_not_count_against_the_ready_limit(install, two_versions, initialize):
    two_versions("register_slowly", core="ready_timeout_seconds = 15")
    process, send = start_raw(install)
    wait_for_line(process.stderr, b"loading slowly")
    (log,) = (install.root / "logs").glob("*.log")
    (server,) = map(int, re.findall(r"pid=(\d+)", log.read_text(encoding="utf-8")))
    for pid in (process.pid, server):
        set_suspended(pid, True)
    time.sleep(20)  # longer than the limit
    set_suspended(process.pid, False)
    time.sleep(1)  # the launcher looks at its clock while the server is still not ready
    set_suspended(server, False)
    send(**initialize)
    assert json.loads(process.stdout.readline())["result"]["serverInfo"]["version"] == "1.1.0"
    assert install.failures("1.1.0") == 0
