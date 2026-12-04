"""The update cycle: a running server fetches a newer version from the fake update source."""

import contextlib
import hashlib
import msvcrt
import shutil
import socket
import subprocess
import time
import zipfile
from pathlib import Path

import anyio
import pytest
from conftest import USER_ENV
from mcp import Client

from local_mcp_core.install import in_use, rename_when_free

OWN = ("pyproject.toml", "config.default.toml")  # what differs between published versions


@pytest.fixture(scope="session")
def base_zip(built, tmp_path_factory):
    """The built version package zipped once, without the files each publication writes."""
    package = built[0]
    path = tmp_path_factory.mktemp("publish") / "base.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as zipped:
        for file in package.rglob("*"):
            if file.relative_to(package).as_posix() not in OWN:
                zipped.write(file, file.relative_to(package))
    return path


class Source:
    """The folder the fake update source reads, and the settings that point a version at it."""

    def __init__(self, directory, base_zip, built):
        self.directory = directory
        self.directory.mkdir()
        self.base_zip = base_zip
        self.pyproject = (built[0] / "pyproject.toml").read_text(encoding="utf-8")

    def settings(self, directory=None, interval=1):
        """Lines for `[core]` that make a version check this source every `interval` seconds."""
        return (
            f"update_check_interval_seconds = {interval}\n"
            f"[update_source]\nfake_directory = '{directory or self.directory}'"
        )

    def publish(self, version, register="register", config=None, extra=None, sha256=None, port=0):
        """A version package and its `.sha256`. `config` replaces the lines of `[core]`."""
        package = self.directory / f"blackbox-mcp-{version}-win-amd64.zip"
        partial = package.with_suffix(".tmp")
        shutil.copyfile(self.base_zip, partial)
        pyproject = self.pyproject.replace('"1.0.0"', f'"{version}"')
        pyproject = pyproject.replace("blackbox_mcp:register", f"blackbox_mcp:{register}")
        with zipfile.ZipFile(partial, "a") as zipped:
            zipped.writestr("pyproject.toml", pyproject)
            zipped.writestr(
                "config.default.toml",
                f"[core]\nhttp_port = {port}\n{self.settings() if config is None else config}\n",
            )
            for name, content in (extra or {}).items():
                zipped.writestr(name, content)
        digest = hashlib.sha256(partial.read_bytes()).hexdigest() if sha256 is None else sha256
        if digest:
            package.with_name(package.name + ".sha256").write_text(f"{digest}  {package.name}\n")
        partial.replace(package)  # appears complete, as an upload does
        return package


@pytest.fixture
def source(tmp_path, base_zip, built):
    return Source(tmp_path / "source", base_zip, built)


def wait_until(condition, timeout=90):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.1)


def logged(install):
    files = (install.root / "logs").glob("*.log")
    return "".join(path.read_text(encoding="utf-8", errors="replace") for path in files)


def version_dirs(install):
    return sorted(path.name for path in (install.root / "versions").iterdir())


@contextlib.contextmanager
def serving(install, *args):
    """A server started through the launcher, left running; closed the way a client does."""
    process = install.popen(
        *args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    yield process
    assert process.poll() is None, "the server must not stop for an update"
    if "--http" in args:
        install.kill_tree(process)
    else:
        process.stdin.close()
        assert process.wait(timeout=20) == 0


async def served_version(install):
    async with install.stdio_client() as client:
        return client.server_info.version


@pytest.mark.anyio
@pytest.mark.parametrize("args", [(), ("--http",)], ids=["stdio", "http"])
async def test_a_newer_version_runs_from_the_next_start(install, source, args):
    install.add_version("1.0.0", core=source.settings())
    # A `healthy` in a package would stop the launcher from ever rolling that version back.
    source.publish("1.1.0", extra={"healthy": ""})
    with serving(install, *args):
        wait_until(lambda: "1.1.0" in version_dirs(install))
        assert not install.healthy("1.1.0") and not (install.root / "data").exists()
    assert await served_version(install) == "1.1.0"
    assert install.healthy("1.1.0")
    assert version_dirs(install) == ["1.0.0", "1.1.0"]  # nothing unfinished left over
    assert not list((install.root / "state").rglob("*.zip"))


def test_only_the_newest_of_several_versions_is_fetched(install, source):
    install.add_version("1.0.0", core=source.settings())
    for version in ("0.9.0", "1.2.0", "1.10.0"):  # 1.10.0 is the newest as numbers only
        source.publish(version)
    with serving(install):
        wait_until(lambda: "no version newer than 1.10.0" in logged(install))
    assert version_dirs(install) == ["1.0.0", "1.10.0"]


def test_without_a_newer_version_nothing_happens(install, source):
    install.add_version("1.0.0", core=source.settings())
    source.publish("0.9.0")
    with serving(install):
        wait_until(lambda: logged(install).count("no version newer than 1.0.0") >= 2)
    assert version_dirs(install) == ["1.0.0"]


@pytest.mark.parametrize(
    ("sha256", "message"),
    [("0" * 64, "does not match its SHA-256"), ("", "has no valid SHA-256")],
    ids=["wrong", "missing"],
)
def test_a_package_without_the_right_sha256_is_not_installed(install, source, sha256, message):
    install.add_version("1.0.0", core=source.settings())
    source.publish("1.1.0", sha256=sha256)
    with serving(install):
        wait_until(lambda: logged(install).count(message) >= 2)  # tried again, not marked bad
    assert version_dirs(install) == ["1.0.0"] and not install.bad("1.1.0")
    assert not list((install.root / "state").rglob("*.zip"))


def test_an_interrupted_download_is_started_over_and_counted(install, source):
    install.add_version("1.0.0", core=source.settings())
    package = source.publish("1.1.0")
    interrupt = package.with_name(package.name + ".interrupt")
    interrupt.touch()
    with serving(install):
        wait_until(lambda: "was interrupted 2 time(s) before" in logged(install))
        assert version_dirs(install) == ["1.0.0"]
        interrupt.unlink()
        wait_until(lambda: "1.1.0" in version_dirs(install))
    assert "TransientError: simulated interrupted download" in logged(install)
    assert not install.bad("1.1.0")


@pytest.mark.parametrize(
    ("kind", "name"), [("transient", "TransientError"), ("permanent", "PermanentError")]
)
def test_an_error_of_the_source_is_logged_and_asked_again_later(install, source, kind, name):
    install.add_version("1.0.0", core=source.settings())
    source.publish("1.1.0")
    error = source.directory / "error"
    error.write_text(kind, encoding="utf-8")
    with serving(install):
        wait_until(lambda: f"update check failed, {name}" in logged(install))
        error.unlink()
        wait_until(lambda: "1.1.0" in version_dirs(install))
    assert not install.bad("1.1.0")


def test_a_version_failing_its_self_check_is_marked_bad_and_left(install, source):
    install.add_version("1.0.0", core=source.settings())
    source.publish("1.1.0", register="register_crash")
    with serving(install):
        wait_until(lambda: "version 1.1.0 is marked bad: not downloaded" in logged(install))
    assert install.bad("1.1.0") and install.failures("1.1.0") == 0
    assert version_dirs(install) == ["1.0.0"]
    assert logged(install).count("downloading version 1.1.0") == 1
    assert "broken on purpose" in logged(install)


@pytest.mark.parametrize("has_source", [True, False], ids=["query-fails", "no-source"])
def test_a_version_that_cannot_query_its_source_is_not_activated(
    install, source, tmp_path, has_source
):
    install.add_version("1.0.0", core=source.settings())
    broken = tmp_path / "unreachable"  # where the new version's own settings point
    broken.mkdir()
    (broken / "error").write_text("transient", encoding="utf-8")
    source.publish("1.1.0", config=source.settings(broken) if has_source else "")
    with serving(install):
        # Twice: not marked bad, so downloaded in full again.
        wait_until(lambda: logged(install).count("could not query its update source") >= 2)
    assert "1.1.0" not in version_dirs(install)
    assert not install.bad("1.1.0")


def test_only_the_holder_of_the_lock_updates(install, source):
    install.add_version("1.0.0", core=source.settings())
    source.publish("1.1.0")
    (install.root / "state").mkdir()
    with (install.root / "state" / "update.lock").open("a") as lock:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)  # as another instance would
        with serving(install):
            wait_until(lambda: logged(install).count("another instance is updating") >= 2)
            assert "downloading" not in logged(install)
            lock.close()  # released, as by a process that died
            wait_until(lambda: "1.1.0" in version_dirs(install))


def test_a_client_closing_mid_update_leaves_nothing_in_the_way(install, source):
    install.add_version("1.0.0", core=source.settings())
    source.publish("1.1.0", register="register_hang")
    python = install.root / "versions" / "1.1.0.partial" / "runtime" / "python.exe"
    pipe = subprocess.PIPE
    process = install.popen(stdin=pipe, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wait_until(lambda: "loading Black Box version 1.1.0" in logged(install))  # self-checking
    closed = time.monotonic()
    process.stdin.close()
    process.wait(timeout=20)
    assert time.monotonic() - closed < 0.3
    wait_until(lambda: not in_use(python), timeout=5)  # the self-check went with the server
    assert not install.bad("1.1.0")

    source.publish("1.1.0")
    with serving(install):
        wait_until(lambda: "1.1.0" in version_dirs(install))
    assert version_dirs(install) == ["1.0.0", "1.1.0"]


def test_versions_older_than_the_previous_healthy_one_are_removed(install, source):
    versions = install.root / "versions"
    install.add_version("1.0.0", core=source.settings())
    for version in ("0.7.0", "0.8.0", "0.9.0", "0.9.5"):
        # Enough of a version: a runtime that can run, here the launcher's Python.
        shutil.copytree(install.root / "launcher", versions / version / "runtime")
        (versions / version / "healthy").touch()
    (versions / "0.9.5" / "healthy").unlink()  # never ran: not the previous healthy one
    (versions / "0.6.0").mkdir()  # only partly deleted last time
    command = [versions / "0.8.0" / "runtime" / "python.exe", "-c", "input()"]
    old = subprocess.Popen(command, stdin=subprocess.PIPE, env=USER_ENV)
    install.processes.append(old)
    with serving(install):
        wait_until(lambda: "no version newer than" in logged(install))
        assert version_dirs(install) == ["0.8.0", "0.9.0", "0.9.5", "1.0.0"]
        assert (versions / "0.8.0" / "healthy").is_file()  # in use: left whole
        old.communicate(b"\n", timeout=20)
        wait_until(lambda: version_dirs(install) == ["0.9.0", "0.9.5", "1.0.0"])


# A package registering an implementation, as the internal one does.
PLUGIN = """\
import logging
import time
from pathlib import Path

from local_mcp_core.fake_source import FakeSource


def create(app_name, settings):
    logging.getLogger(__name__).info("created for %s with %s", app_name, sorted(settings))
    time.sleep(settings.get("stall", 0))
    return FakeSource(Path(settings["folder"]))
"""
SITE = "runtime/Lib/site-packages/"
PLUGIN_FILES = {
    SITE + "my_source.py": PLUGIN,
    SITE + "my_source-1.0.dist-info/METADATA": "Metadata-Version: 2.1\nName: my-source\n",
    SITE + "my_source-1.0.dist-info/entry_points.txt": (
        "[local_mcp.update_source]\nmine = my_source:create\n"
    ),
}


def add_plugin(version_dir):
    for name, content in PLUGIN_FILES.items():
        (version_dir / name).parent.mkdir(exist_ok=True)
        (version_dir / name).write_text(content, encoding="utf-8")


def plugin_settings(source, stall=0):
    return (
        "update_check_interval_seconds = 1\n"
        f"[update_source]\nfolder = '{source.directory}'\nstall = {stall}"
    )


def test_an_installed_entry_point_is_the_update_source(install, source):
    add_plugin(install.add_version("1.0.0", core=plugin_settings(source)))
    source.publish("1.1.0", config=plugin_settings(source), extra=PLUGIN_FILES)
    with serving(install):
        wait_until(lambda: "1.1.0" in version_dirs(install))
    assert "created for blackbox-mcp with ['folder', 'stall']" in logged(install)


def test_without_an_implementation_there_is_no_automatic_update(install, source):
    install.add_version("1.0.0", core="update_check_interval_seconds = 1")
    source.publish("1.1.0")
    with serving(install):
        wait_until(lambda: "no update source installed" in logged(install))
    assert version_dirs(install) == ["1.0.0"] and not (install.root / "state").exists()


@pytest.mark.anyio
async def test_a_stalled_update_source_does_not_delay_the_start(install, source):
    add_plugin(install.add_version("1.0.0", core=plugin_settings(source, stall=120)))
    started = time.monotonic()
    assert await served_version(install) == "1.0.0"
    assert time.monotonic() - started < 30


@pytest.mark.anyio
async def test_an_old_launcher_runs_and_updates_packages_of_this_core(install, source):
    """`launcher_0_1_0.py` is a copy of launcher.py as computers installed with core 0.1.0 have
    it. Installed launchers never change: from that release on, never edit the copy."""
    old = Path(__file__).with_name("launcher_0_1_0.py")
    shutil.copy(old, install.root / "launcher" / "launcher.py")
    install.add_version("1.0.0", core=source.settings())
    source.publish("1.1.0")
    with serving(install):
        wait_until(lambda: "1.1.0" in version_dirs(install))
    assert await served_version(install) == "1.1.0"
    assert install.healthy("1.1.0")  # the old launcher and the new core agree on the marker
    install.add_version("1.2.0", register="register_crash")
    assert await served_version(install) == "1.1.0"
    assert install.failures("1.2.0") == 1


def listening(install, process):
    """Wait until the HTTP server, whichever version that is by now, takes connections."""

    def connects():
        assert process.poll() is None, "the launcher must keep running"
        with contextlib.suppress(OSError):
            socket.create_connection(("127.0.0.1", install.port), timeout=1).close()
            return True

    wait_until(connects)


def start_http(install):
    process = install.popen("--http", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    listening(install, process)
    return process


def url(install):
    return f"http://127.0.0.1:{install.port}/mcp"


async def http_version(install):
    async with Client(url(install)) as client:
        return client.server_info.version


def prepare(install, version, **options):
    """A version for the same port, complete but not in place yet: call the result to put it
    there, as another instance's updater does."""
    port = install.port
    target = install.add_version(version, **options)
    (target / "config.default.toml").write_text(f"[core]\nhttp_port = {port}\n", "utf-8")
    install.port = port
    partial = rename_when_free(target, target.with_name(f"{version}.partial"))
    return lambda: rename_when_free(partial, target)


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_an_idle_http_server_restarts_into_the_new_version(install, source, mode):
    install.add_version("1.0.0", core=f"http_idle_restart_seconds = 2\n{source.settings()}")
    process = start_http(install)
    source.publish("1.1.0", port=install.port)
    # A client that stays connected, with its long-lived stream open, is not a busy one.
    with contextlib.suppress(Exception):  # the restart cuts it off
        async with Client(url(install), mode=mode) as client:
            stream = contextlib.nullcontext()
            if mode != "legacy":
                stream = client.listen(tools_list_changed=True)
            async with stream:
                await anyio.to_thread.run_sync(wait_until, lambda: install.healthy("1.1.0"))
    listening(install, process)  # the same launcher, the same port
    assert await http_version(install) == "1.1.0"


@pytest.mark.anyio
async def test_http_restarts_only_after_the_idle_time_without_requests(install):
    install.add_version("1.0.0", core="http_idle_restart_seconds = 3")
    activate = prepare(install, "1.1.0")
    process = start_http(install)
    finished = []

    async with Client(url(install)) as client:

        async def call():  # takes 10 s
            assert not (await client.call_tool("slow", {})).is_error
            finished.append(time.monotonic())

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(call)
            await anyio.sleep(1)
            activate()
    assert not install.healthy("1.1.0")
    wait_until(lambda: install.healthy("1.1.0"))
    assert time.monotonic() - finished[0] >= 3
    listening(install, process)
    assert await http_version(install) == "1.1.0"


def test_a_new_version_failing_after_the_idle_restart_is_rolled_back(install):
    install.add_version("1.0.0", core="http_idle_restart_seconds = 2")
    activate = prepare(install, "1.1.0", register="register_crash")
    process = start_http(install)
    activate()
    wait_until(lambda: install.bad("1.1.0"))  # tried twice, an idle time apart
    listening(install, process)
    assert anyio.run(http_version, install) == "1.0.0"
    time.sleep(5)  # marked bad: no restart for it any more
    assert install.failures("1.1.0") == 2
    assert logged(install).count("restarting") == 2
    assert anyio.run(http_version, install) == "1.0.0"
