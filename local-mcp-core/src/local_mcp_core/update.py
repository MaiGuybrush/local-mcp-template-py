"""Fetch newer versions in the background of a serving, installed server.

A check: take the lock, tidy up, ask the update source, download, verify the SHA-256, unpack to
`versions\\<v>.partial`, let that version check itself and query the source, and rename it into
place. The launcher picks it up at the next start, which an idle HTTP server brings about itself.

The process can vanish at any moment (stdin EOF ends in `os._exit`), so nothing here relies on
being finished: whatever is left over is removed at the next check.

Frozen once released, because an installed version runs these on a newer one:
`runtime\\python.exe -m local_mcp_core --self-check` and `--check-update-source`, exit code 0
for success.
"""

import contextlib
import hashlib
import logging
import msvcrt
import re
import shutil
import subprocess
import threading
import time
import tomllib
import zipfile
from pathlib import Path

from . import config, logs
from .install import SELF_CHECK_TIMEOUT, installed, number, rename_when_free, usable
from .server import idle_seconds
from .update_source import UpdateSource, UpdateSourceError, load

log = logging.getLogger(__name__)

VERSION = re.compile(r"\d+(\.\d+)*")  # it becomes a directory name, and the launcher orders by it
# A client killing the whole process tree may take the self-check first: wait this long, so that
# it takes the server too before the version is marked bad for good.
KILL_GRACE = 0.5


def start() -> None:
    """Begin checking for updates. Call once ready; only an installed server has anything to do."""
    if version_dir := config.installed_version_dir():
        threading.Thread(target=_run, args=(version_dir,), name="update", daemon=True).start()


def restart_when_idle(server) -> threading.Event:
    """HTTP mode: tell `server` (uvicorn's) to exit once a newer version is in place and no
    request has been in progress for a while. The returned event is set if that is why."""
    restart = threading.Event()
    if version_dir := config.installed_version_dir():
        args = (version_dir, server, restart)
        threading.Thread(target=_watch, args=args, name="restart", daemon=True).start()
    return restart


def _watch(version_dir: Path, server, restart: threading.Event) -> None:
    root = version_dir.parent.parent
    state = config.home_dir(version_dir) / "state"
    while True:
        time.sleep(1)
        if idle_seconds() >= config.current()["core"]["http_idle_restart_seconds"]:
            # Read from disk: another instance may have downloaded it.
            newest = usable(root, state)[0].name
            if number(newest) > number(version_dir.name):
                break
    log.info("version %s is ready and the server is idle: restarting", newest)
    restart.set()
    server.should_exit = True


def _project(version_dir: Path) -> dict:
    return tomllib.loads((version_dir / "pyproject.toml").read_text(encoding="utf-8"))["project"]


def _own_source(version_dir: Path) -> UpdateSource | None:
    return load(_project(version_dir)["name"], config.current()["update_source"])


def query_own_source(version_dir: Path) -> None:
    """`--check-update-source`: this version, with its own settings, can still ask for updates.

    A version that cannot would leave the computer without updates for good, so it raises.
    """
    logs.apply(config.use(version_dir))
    source = _own_source(version_dir)
    if source is None:
        raise RuntimeError("this version has no update source")
    source.latest_candidate(_project(version_dir)["version"])


def _run(version_dir: Path) -> None:
    try:
        source = _own_source(version_dir)
    except Exception:
        log.exception("the update source could not be loaded: no automatic update")
        return
    if source is None:
        log.info("no update source installed: no automatic update")
        return
    root = version_dir.parent.parent
    state = config.home_dir(version_dir) / "state"
    while True:
        try:
            _check(source, root, state)
        except UpdateSourceError as error:
            log.warning("update check failed, %s: %s", type(error).__name__, error)
        except Exception:
            log.exception("update check failed")
        time.sleep(max(1, config.current()["core"]["update_check_interval_seconds"]))


@contextlib.contextmanager
def _lock(path: Path):
    """Whether this process got the lock. Windows releases it when a process dies."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as file:  # closing it releases the lock
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            yield False
        else:
            yield True


def _check(source: UpdateSource, root: Path, state: Path) -> None:
    logs.cleanup()
    with _lock(state / "update.lock") as locked:
        if not locked:
            log.info("another instance is updating")
            return
        for partial in (root / "versions").glob("*.partial"):
            shutil.rmtree(partial, ignore_errors=True)
        for archive in (state / "download").glob("*.zip"):
            archive.unlink(missing_ok=True)
        _remove_old_versions(root)

        current = installed(root)[0].name
        candidate = source.latest_candidate(current)
        if candidate is None:
            log.info("no version newer than %s", current)
        elif not VERSION.fullmatch(candidate) or number(candidate) <= number(current):
            log.warning("update source offered %r, not a version newer than %s", candidate, current)
        elif (state / "bad" / candidate).is_file():
            log.info("version %s is marked bad: not downloaded", candidate)
        else:
            _add(source, root, state, candidate)


def _download(source: UpdateSource, state: Path, version: str) -> Path | None:
    """The package of `version` in `state\\download`, or None if it cannot be trusted."""
    info = source.download_info(version)
    if not re.fullmatch(r"[0-9a-fA-F]{64}", info.sha256 or ""):
        log.error("version %s has no valid SHA-256: not downloaded", version)
        return None
    archive = state / "download" / f"{version}.zip"
    archive.parent.mkdir(parents=True, exist_ok=True)
    # One line per attempt, removed on completion: also counts those that died with the process.
    attempts = archive.with_suffix(".attempts")
    if attempts.is_file():
        count = len(attempts.read_text(encoding="utf-8").splitlines())
        log.warning("download of version %s was interrupted %d time(s) before", version, count)
    with attempts.open("a", encoding="utf-8") as file:
        file.write("started\n")
    log.info("downloading version %s, %d bytes", version, info.size)
    source.download(info, archive, lambda written: None)
    attempts.unlink(missing_ok=True)
    with archive.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    if digest != info.sha256.lower():
        log.error("version %s does not match its SHA-256: discarded", version)
        archive.unlink()
        return None
    return archive


def _run_new(version_dir: Path, root: Path, flag: str) -> str | None:
    """Run the new version's own code with `flag`. None on success, otherwise what went wrong."""
    import win32api
    import win32job

    command = [version_dir / "runtime" / "python.exe", "-m", "local_mcp_core", flag]
    # A job that is closed with this process takes the child along, however this process ends.
    job = win32job.CreateJobObject(None, "")
    limits = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
    flags = win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    limits["BasicLimitInformation"]["LimitFlags"] |= flags
    win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, limits)
    try:
        # All three redirected: the child must not get hold of the MCP wire.
        child = subprocess.Popen(
            command,
            cwd=root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        win32job.AssignProcessToJobObject(job, int(child._handle))
        try:
            output = child.communicate(timeout=SELF_CHECK_TIMEOUT)[0]
        except subprocess.TimeoutExpired:
            child.kill()
            child.communicate()
            return f"not done within {SELF_CHECK_TIMEOUT} s"
    finally:
        win32api.CloseHandle(job)
    if child.returncode == 0:
        return None
    return f"exit code {child.returncode}\n{output[-4000:].decode(errors='replace')}"


def _add(source: UpdateSource, root: Path, state: Path, version: str) -> None:
    """Download `version` and put it in `versions`, if it passes every check."""
    if not (archive := _download(source, state, version)):
        return
    staging = root / "versions" / f"{version}.partial"  # not a version number: never launched
    try:
        with zipfile.ZipFile(archive) as zipped:
            zipped.extractall(staging)
        # With it, the launcher would never roll this version back.
        (staging / "healthy").unlink(missing_ok=True)
        if failure := _run_new(staging, root, "--self-check"):
            time.sleep(KILL_GRACE)
            (state / "bad").mkdir(exist_ok=True)
            (state / "bad" / version).touch()
            log.error("version %s failed its self-check, marked bad: %s", version, failure)
        elif failure := _run_new(staging, root, "--check-update-source"):
            # The source may just be unreachable: not marked, downloaded again next time.
            log.warning("version %s could not query its update source: %s", version, failure)
        else:
            rename_when_free(staging, staging.with_name(version))
            log.info("version %s is ready: it runs from the next start", version)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        archive.unlink(missing_ok=True)


def _remove_old_versions(root: Path) -> None:
    """Keep the newest healthy version, the healthy one before it, and everything newer."""
    healthy = [path for path in installed(root) if (path / "healthy").is_file()]
    if not healthy:
        return
    oldest_kept = number(healthy[:2][-1].name)
    # Not installed(): a version only partly deleted last time has no runtime any more.
    for path in (root / "versions").glob("*"):
        if not VERSION.fullmatch(path.name) or number(path.name) >= oldest_kept:
            continue
        try:
            # Windows refuses to delete a running program: then nothing else is touched.
            (path / "runtime" / "python.exe").unlink(missing_ok=True)
        except OSError:
            log.info("old version %s is in use: removed another time", path.name)
            continue
        shutil.rmtree(path, ignore_errors=True)
        log.info("removed old version %s", path.name)
