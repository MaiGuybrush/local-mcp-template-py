"""The installer package, driven the way a user does: unzip, run `install.cmd`.

`LOCALAPPDATA` and the shortcut folder point into the test's temp dir, never the real ones.
"""

import functools
import json
import os
import shutil
import subprocess
from pathlib import Path

import anyio
import pytest
import win32com.client
from conftest import USER_ENV, Install

from local_mcp_core.build import build_installer

PORT = 51234


@pytest.fixture(scope="session")
def make_package(built, tmp_path_factory):
    """An unzipped installer package holding the given version."""

    @functools.cache
    def make(version: str = "1.0.0", broken: bool = False):
        tmp = tmp_path_factory.mktemp("package")
        version_dir = shutil.copytree(built[0], tmp / "version")
        pyproject = version_dir / "pyproject.toml"
        text = pyproject.read_text(encoding="utf-8").replace('"1.0.0"', f'"{version}"')
        pyproject.write_text(text, encoding="utf-8")
        (version_dir / "config.default.toml").write_text(
            f"[core]\nhttp_port = {PORT}\n", encoding="utf-8"
        )
        if broken:
            package = version_dir / "runtime" / "Lib" / "site-packages" / "blackbox_mcp"
            shutil.rmtree(package / "__pycache__")
            with (package / "__init__.py").open("a", encoding="utf-8") as tools:
                tools.write("\nraise RuntimeError('broken on purpose')\n")
        (version_dir / "healthy").touch()  # as after a trial run: must not be packaged
        archive = build_installer(version_dir, tmp / "share")
        assert archive.name == f"blackbox-mcp-{version}-installer.zip"
        shutil.unpack_archive(archive, tmp / "unzipped")
        return tmp / "unzipped"

    return make


class Computer(Install):
    """A user's computer: the install root appears where the installer puts it."""

    def __init__(self, tmp):
        self.env = {**os.environ, **USER_ENV, "LOCALAPPDATA": str(tmp / "appdata")}
        self.env.pop("LOCAL_MCP_HOME", None)
        self.root = tmp / "appdata" / "Test-Dept" / "blackbox-mcp"
        self.desktop = tmp / "desktop"
        self.desktop.mkdir()
        self.shortcut = self.desktop / "blackbox-mcp (HTTP).lnk"
        self.cwd = tmp / "client-cwd"
        self.cwd.mkdir()
        self.processes = []

    def run(self, script, *args) -> subprocess.CompletedProcess:
        return subprocess.run(
            [str(script), *args],
            check=False,
            env=self.env,
            cwd=self.cwd,
            stdin=subprocess.DEVNULL,  # `pause` returns at once
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )

    def install(self, package) -> subprocess.CompletedProcess:
        return self.run(package / "install.cmd", "--shortcut-dir", str(self.desktop))

    def versions(self) -> list[str]:
        return sorted(path.name for path in (self.root / "versions").glob("*"))

    def served_version(self) -> str:
        async def call():
            async with self.stdio_client() as client:
                assert (await client.call_tool("hello", {})).content[0].text == "hello world"
                return client.server_info.version

        return anyio.run(call)


@pytest.fixture
def computer(tmp_path):
    computer = Computer(tmp_path)
    yield computer
    for process in computer.processes:
        computer.kill_tree(process)


def test_first_install(computer, make_package):
    result = computer.install(make_package())

    assert result.returncode == 0, result.stdout
    # The command to register and the HTTP URL, ready to paste.
    assert " ".join(computer.command()) in result.stdout
    assert f"http://127.0.0.1:{PORT}/mcp" in result.stdout
    assert computer.versions() == ["1.0.0"]
    # The self-check ran, wrote no data and did not vouch for the version's health.
    assert not (computer.root / "versions" / "1.0.0" / "healthy").exists()
    logs = "".join(p.read_text("utf-8", "replace") for p in (computer.root / "logs").glob("*.log"))
    assert "mode=self-check" in logs
    assert not (computer.root / "data").exists()
    assert (computer.root / "uninstall.cmd").is_file()
    link = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(computer.shortcut))
    launcher, script = computer.command()
    assert (link.TargetPath.lower(), link.Arguments) == (launcher.lower(), f'"{script}" --http')
    assert computer.served_version() == "1.0.0"


def test_reinstall_keeps_the_users_files_and_only_ever_moves_forward(computer, make_package):
    assert computer.install(make_package()).returncode == 0
    for name in ("config", "data", "state", "logs"):
        (computer.root / name).mkdir(exist_ok=True)
        (computer.root / name / "keep.txt").write_text("mine", encoding="utf-8")
    (computer.root / "config" / "config.toml").write_text("[core]\nhttp_port = 51299\n", "utf-8")
    old = computer.root / "versions" / "1.0.0" / "untouched.txt"
    old.write_text("mine", encoding="utf-8")
    script = computer.root / "launcher" / "launcher.py"
    original = script.read_bytes()

    def reinstall(version):
        script.write_text("broken launcher", encoding="utf-8")
        result = computer.install(make_package(version))
        assert result.returncode == 0, result.stdout
        assert script.read_bytes() == original  # reinstalling repairs the launcher
        for name in ("config", "data", "state", "logs"):
            assert (computer.root / name / "keep.txt").read_text(encoding="utf-8") == "mine"
        assert old.is_file()
        return result.stdout

    assert "http://127.0.0.1:51299/mcp" in reinstall("1.0.0")  # the user's port
    assert computer.versions() == ["1.0.0"]
    reinstall("1.2.0")
    assert computer.versions() == ["1.0.0", "1.2.0"]
    assert computer.served_version() == "1.2.0"
    reinstall("1.1.0")  # older than the newest installed
    assert computer.versions() == ["1.0.0", "1.2.0"]


def test_a_version_that_fails_its_self_check_is_not_installed(computer, make_package):
    assert computer.install(make_package()).returncode == 0
    result = computer.install(make_package("1.1.0", broken=True))

    assert result.returncode == 1, result.stdout
    # Plain words and the log to send to the developer, not a traceback.
    assert "Traceback" not in result.stdout
    (log,) = [line.strip() for line in result.stdout.splitlines() if "\\logs\\install-" in line]
    assert log.startswith(str(computer.root))
    assert "broken on purpose" in Path(log).read_text(encoding="utf-8", errors="replace")
    assert computer.versions() == ["1.0.0"]
    assert computer.served_version() == "1.0.0"


def test_a_version_marked_bad_is_not_reported_as_installed(computer, make_package):
    def mark_bad(version):
        (computer.root / "state" / "bad").mkdir(parents=True, exist_ok=True)
        (computer.root / "state" / "bad" / version).touch()

    def reinstall(version):
        result = computer.install(make_package(version))
        assert result.returncode == 0, result.stdout
        return result.stdout

    # With no other version the launcher runs it all the same: installed.
    mark_bad("1.0.0")
    assert "故障" not in reinstall("1.0.0")
    assert computer.versions() == ["1.0.0"]
    assert computer.served_version() == "1.0.0"

    # Marked bad by an update that failed, so not installed: the one that works is kept.
    mark_bad("1.1.0")
    output = reinstall("1.1.0")
    assert "1.1.0 在這台電腦上已標記為故障" in output and "開發者" in output
    assert "Black Box 1.0.0" in output
    assert computer.versions() == ["1.0.0"]

    # Installed, then rolled back.
    reinstall("1.2.0")
    mark_bad("1.2.0")
    output = reinstall("1.2.0")
    assert "1.2.0 在這台電腦上已標記為故障" in output and "Black Box 1.0.0" in output
    assert computer.served_version() == "1.0.0"


def test_a_running_launcher_blocks_install_and_uninstall(computer, make_package, initialize):
    assert computer.install(make_package()).returncode == 0
    process = computer.popen(stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    process.stdin.write(json.dumps(initialize).encode() + b"\n")
    process.stdin.flush()
    assert process.stdout.readline()  # the launcher has read its script and the server serves
    script = computer.root / "launcher" / "launcher.py"
    script.write_text("# left alone\n", encoding="utf-8")

    result = computer.install(make_package("1.2.0"))
    assert result.returncode == 1, result.stdout
    assert "OpenWork" in result.stdout
    result = computer.run(computer.root / "uninstall.cmd", "--purge")
    assert result.returncode == 1, result.stdout
    assert "OpenWork" in result.stdout

    assert process.poll() is None  # nobody was killed
    assert script.read_text(encoding="utf-8") == "# left alone\n"
    assert computer.versions() == ["1.0.0"]
    assert (computer.root / "uninstall.cmd").is_file() and computer.shortcut.is_file()


def test_uninstall_keeps_settings_and_data_unless_purged(computer, make_package):
    assert computer.install(make_package()).returncode == 0
    for name in ("config", "data", "state"):
        (computer.root / name).mkdir(exist_ok=True)
        (computer.root / name / "file.txt").write_text("mine", encoding="utf-8")

    result = computer.run(computer.root / "uninstall.cmd")
    assert result.returncode == 0, result.stdout
    left = sorted(path.name for path in computer.root.iterdir())
    assert left == ["config", "data", "logs", "uninstall.cmd"]
    assert (computer.root / "data" / "file.txt").is_file()
    assert not computer.shortcut.exists()

    # Installing again brings it back with what was kept; a port that is none is not shown.
    (computer.root / "config" / "config.toml").write_text("[core]\nhttp_port = 70000\n", "utf-8")
    again = computer.install(make_package())
    assert again.returncode == 0, again.stdout
    assert f"http://127.0.0.1:{PORT}/mcp" in again.stdout
    assert computer.served_version() == "1.0.0"

    result = computer.run(computer.root / "uninstall.cmd", "--purge")
    assert result.returncode == 0, result.stdout
    assert not computer.root.parent.exists()  # the department folder too, being empty
    assert not computer.shortcut.exists()
