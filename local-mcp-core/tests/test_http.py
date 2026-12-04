"""HTTP mode seen from the network: who can reach it, and one instance per port."""

import http.client
import json
import socket
import subprocess
import sys

import pytest

COMMAND = [sys.executable, "-m", "local_mcp_core", "--http"]


@pytest.fixture
def server(project, port, wait_for_port):
    """The port of a running HTTP server."""
    with (project / "output.txt").open("wb") as output:
        process = subprocess.Popen(COMMAND, stdout=output, stderr=output)
        try:
            wait_for_port(port, process)
            yield port
        finally:
            process.kill()
            process.wait()


def post(initialize, port, host, origin=None):
    """The status of an `initialize` request sent with exactly this Host and Origin."""
    body = json.dumps(initialize).encode()
    headers = {
        "Host": host.format(port=port),
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "Content-Length": str(len(body)),
    }
    if origin is not None:
        headers["Origin"] = origin.format(port=port)
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        connection.putrequest("POST", "/mcp", skip_host=True)
        for name, value in headers.items():
            connection.putheader(name, value)
        connection.endheaders(body)
        return connection.getresponse().status
    finally:
        connection.close()


@pytest.mark.parametrize(
    ("host", "status"),
    [
        ("127.0.0.1:{port}", 200),
        ("localhost:{port}", 200),
        ("LocalHost:{port}", 200),
        ("evil.com", 421),
        ("evil.com:{port}", 421),
        ("192.168.1.5:{port}", 421),
        ("localhost.evil.com", 421),
        ("localhost:1.evil.com", 421),
    ],
)
def test_only_a_loopback_host_is_served(server, initialize, host, status):
    assert post(initialize, server, host) == status


@pytest.mark.parametrize(
    ("origin", "status"),
    [
        ("http://localhost:3000", 200),
        ("http://127.0.0.1:{port}", 200),
        ("http://localhost", 200),
        ("https://localhost:8443", 200),
        ("http://[::1]:3000", 200),
        ("http://evil.com", 403),
        ("https://localhost.evil.com", 403),
        ("http://localhost:1.evil.com", 403),
        ("http://localhost@evil.com", 403),
        ("null", 403),
        ("", 403),
    ],
)
def test_with_an_origin_only_a_loopback_one_is_served(server, initialize, origin, status):
    assert post(initialize, server, "127.0.0.1:{port}", origin) == status


def test_it_listens_on_127_0_0_1_only(server):
    # Also loopback, but a server on 0.0.0.0 would answer it.
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.2", server), timeout=2)


def test_a_busy_port_is_logged_and_has_its_own_exit_code(project, port):
    with socket.socket() as occupant:
        occupant.bind(("127.0.0.1", port))
        occupant.listen()
        done = subprocess.run(COMMAND, check=False, capture_output=True, timeout=20)

    assert done.returncode == 10, done.stderr
    assert done.stdout == b""
    [log] = (project / ".dev" / "logs").iterdir()
    for written in (log.read_text(encoding="utf-8"), done.stderr.decode(errors="replace")):
        assert f"cannot listen on 127.0.0.1:{port}" in written


def test_an_override_out_of_range_never_stops_the_start(project, port, wait_for_port):
    (project / ".dev" / "config").mkdir(parents=True)
    # 70000 is no port; a retention of 10**400 days cannot even be subtracted from the clock.
    override = f"[core]\nhttp_port = 70000\nlog_retention_days = {10**400}\n"
    (project / ".dev" / "config" / "config.toml").write_text(override, encoding="utf-8")
    with (project / "output.txt").open("wb") as output:
        process = subprocess.Popen(COMMAND, stdout=output, stderr=output)
        try:
            wait_for_port(port, process)  # the default's
        finally:
            process.kill()
            process.wait()

    written = (project / "output.txt").read_text(encoding="utf-8", errors="replace")
    assert "WARNING" in written and "core.http_port ignored: out of range" in written


def test_a_second_instance_exits_and_leaves_the_first_serving(server, initialize):
    done = subprocess.run(COMMAND, check=False, capture_output=True, timeout=20)

    assert done.returncode == 10, done.stderr
    assert post(initialize, server, "127.0.0.1:{port}") == 200
