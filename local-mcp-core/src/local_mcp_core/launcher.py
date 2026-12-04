"""The launcher: run the newest installed version, or the one before it if that one fails before
it is ready. stdout belongs to MCP. Installed once and never updated: standard library only, one
file. Frozen with it: the layout, `python.exe -m local_mcp_core <args>`, exit codes PORT_BUSY_EXIT
and RESTART_EXIT, `[core] ready_timeout_seconds` (default and override settings), and
    versions\\<v>\\healthy  written by the server just before it serves: never rolled back after
    state\\failed\\<v>      one line per start that failed before that
    state\\bad\\<v>         written at the second failure: not run while another version can be
"""

import contextlib
import ctypes
import math
import msvcrt
import os
import re
import subprocess
import sys
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOME = Path(os.environ.get("LOCAL_MCP_HOME") or ROOT).resolve()
PORT_BUSY_EXIT = 10  # localhost.PORT_BUSY_EXIT
RESTART_EXIT = 11  # localhost.RESTART_EXIT
# A client killing the whole process tree may take the server first: wait this long, so that it
# takes the launcher too before anything is held against the version.
KILL_GRACE = 0.2
# A longer step between two looks at the clock means the computer slept: not counted.
MAX_STEP = 1.0


def versions():
    """The directory of every version worth running, newest first."""
    found = sorted(
        (tuple(map(int, path.name.split("."))), path)
        for path in (ROOT / "versions").glob("*")
        # Skips build leftovers, and old versions that cleanup could only partly delete.
        if re.fullmatch(r"\d+(\.\d+)*", path.name) and (path / "runtime/python.exe").is_file()
    )
    found = [path for _, path in reversed(found)]
    bad = HOME / "state/bad"
    usable = [v for v in found if (v / "healthy").is_file() or not (bad / v.name).is_file()]
    return usable or found  # all bad: trying one beats refusing to start


def ready_timeout(version):
    seconds = 15
    for path in (version / "config.default.toml", HOME / "config/config.toml"):
        with contextlib.suppress(OSError, ValueError, RecursionError, KeyError, TypeError):
            core = tomllib.loads(path.read_text(encoding="utf-8-sig"))["core"]
            value = core["ready_timeout_seconds"]
            if type(value) is int and 0 < value <= 365 * 86400:  # the range in config.py
                seconds = value
    return seconds


def client_left():
    """Whether stdin is a pipe whose other end was closed, found out without reading from it."""
    # FILE_PIPE_LOCAL_INFORMATION. PeekNamedPipe does not tell while unread bytes remain.
    info, status = (ctypes.c_ulong * 10)(), (ctypes.c_void_p * 2)()
    try:
        stdin = ctypes.c_void_p(msvcrt.get_osfhandle(0))
    except OSError:
        return False
    query = ctypes.windll.ntdll.NtQueryInformationFile
    failed = query(stdin, status, info, ctypes.sizeof(info), 24)  # fails if it is no pipe
    return not failed and info[8] == 4  # NamedPipeState is FILE_PIPE_CLOSING_STATE


def record_failure(version, reason):
    """Count a failed start, mark the version bad at the second, and leave a trace."""
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    message = f"launcher: version {version.name} failed before it was ready: {reason}"
    with contextlib.suppress(OSError):
        count = HOME / "state/failed" / version.name
        count.parent.mkdir(parents=True, exist_ok=True)
        with count.open("a", encoding="utf-8") as file:
            file.write(f"{now} {reason}\n")
        if len(count.read_text(encoding="utf-8").splitlines()) >= 2:
            (HOME / "state/bad").mkdir(exist_ok=True)
            (HOME / "state/bad" / version.name).touch()
            message += "; marked bad"
    with contextlib.suppress(OSError):
        (HOME / "logs").mkdir(parents=True, exist_ok=True)
        log = HOME / "logs" / f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}-launcher.log"
        with log.open("a", encoding="utf-8") as file:
            file.write(f"{now} WARNING {message}\n")
    with contextlib.suppress(OSError):
        print(message, file=sys.stderr, flush=True)


def run(version, can_fall_back):
    """Run one version to its end. Returns its exit code, and whether to run an older one."""
    healthy = version / "healthy"
    python = version / "runtime/python.exe"
    child = subprocess.Popen([python, "-m", "local_mcp_core", *sys.argv[1:]])
    # With nothing to fall back to, killing a slow start would help nobody.
    remaining = ready_timeout(version) if can_fall_back else math.inf
    last = time.monotonic()
    while not healthy.is_file() and child.poll() is None and remaining > 0:
        with contextlib.suppress(subprocess.TimeoutExpired):
            child.wait(0.05)
        now = time.monotonic()
        remaining, last = remaining - min(now - last, MAX_STEP), now
    if healthy.is_file():
        return child.wait(), False
    reason = f"exit code {child.returncode}"
    if child.poll() is None:
        child.kill()
        child.wait()
        reason = "not ready in time"
    elif child.returncode == PORT_BUSY_EXIT:
        return child.returncode, False
    time.sleep(KILL_GRACE)
    # Ready after all (another instance, or just now), or the client gave up: no failure.
    if healthy.is_file() or client_left():
        return child.returncode, False
    record_failure(version, reason)
    return child.returncode, can_fall_back


def main():
    code = RESTART_EXIT
    while code == RESTART_EXIT:  # HTTP mode, idle, a newer version in place: pick again
        available = versions()
        if not available:
            sys.exit(f"no installed version under {ROOT}; please run the installer package again")
        for version in available:
            code, fall_back = run(version, can_fall_back=version != available[-1])
            if not fall_back:
                break
    sys.exit(code)


if __name__ == "__main__":
    main()
