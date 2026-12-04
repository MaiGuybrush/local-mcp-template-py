"""Keep HTTP mode to this machine, with one instance per port."""

import logging
import re
import socket
import sys

from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import PlainTextResponse

HOST = "127.0.0.1"
# HTTP mode could not take its port, normally because another instance has it. Not a fault of
# this version: the launcher must not roll back on it.
PORT_BUSY_EXIT = 10
# An idle server leaving for a newer version: the launcher picks again and starts it.
RESTART_EXIT = 11

log = logging.getLogger(__name__)

_LOOPBACK = rb"(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?"
_HOST = re.compile(_LOOPBACK, re.IGNORECASE)
_ORIGIN = re.compile(rb"https?://" + _LOOPBACK, re.IGNORECASE)


def _refusal(headers) -> tuple[int, str] | None:
    hosts = [value for name, value in headers if name == b"host"]
    if not hosts or not all(map(_HOST.fullmatch, hosts)):
        return 421, "Host"
    if not all(_ORIGIN.fullmatch(value) for name, value in headers if name == b"origin"):
        return 403, "Origin"
    return None


def app(mcp):
    """The Streamable HTTP app of `mcp`, answering only to loopback `Host` and `Origin`.

    Stops web pages from reaching the server, DNS rebinding included. The SDK's own check is
    off: its port wildcard is a prefix match, which lets `localhost:1.evil.com` through.
    """
    unchecked = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    inner = mcp.streamable_http_app(transport_security=unchecked)

    async def guarded(scope, receive, send):
        if scope["type"] == "http" and (refusal := _refusal(scope["headers"])):
            status, header = refusal
            log.warning("request refused: %s is not loopback", header)
            await PlainTextResponse(f"Invalid {header} header", status)(scope, receive, send)
        else:
            await inner(scope, receive, send)

    return guarded


def bind(port: int) -> socket.socket:
    """Take the port, which makes this the only instance on it. Not listening yet."""
    sock = socket.socket()
    # Without it, Windows lets a second socket share a port that is already served.
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        sock.bind((HOST, port))
    except OSError as error:
        sock.close()
        log.error("cannot listen on %s:%d: %s", HOST, port, error)
        sys.exit(PORT_BUSY_EXIT)
    return sock
