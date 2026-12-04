"""Launcher black-box harness: a temporary install root, driven only through the launcher.

One version package is built per test run from a throwaway generated project (needs uv and,
the first time, the internet). `install.add_version()` copies it under another version number.
The package's .pyc files are never revalidated: a test that edits a copied .py must also delete
the matching __pycache__ entry.
"""

import os
import re
import shutil
import socket
import subprocess
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters

from local_mcp_core.build import build_launcher, build_version

CORE = Path(__file__).parents[2]

PYPROJECT = f"""\
[project]
name = "blackbox-mcp"
version = "1.0.0"
requires-python = "==3.12.*"
dependencies = ["local-mcp-core"]

[tool.local-mcp]
register = "blackbox_mcp:register"
display-name = "Black Box"
department-folder = "Test-Dept"

[tool.uv.sources]
local-mcp-core = {{ path = "{CORE.as_posix()}" }}

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/blackbox_mcp"]
"""

TOOLS = """\
import os
import time

import win32api


def register(mcp):
    @mcp.tool()
    def hello(name: str = "world") -> str:
        return f"hello {name}"

    @mcp.tool()
    def uses_pywin32() -> bool:
        return win32api.GetCurrentProcessId() == os.getpid()

    @mcp.tool()
    def slow() -> None:
        print("slow started", flush=True)
        time.sleep(10)

    @mcp.tool()
    def die() -> None:
        os._exit(7)


# Broken or sluggish versions: `add_version(..., register="register_crash")` and so on.
def register_crash(mcp):
    print("loading, then crashing", flush=True)
    time.sleep(0.5)
    raise RuntimeError("broken on purpose")


def register_hang(mcp):
    print("loading, then hanging", flush=True)
    time.sleep(60)


def register_slowly(mcp):
    print("loading slowly", flush=True)
    time.sleep(3)
    register(mcp)
"""

# A user computer: no Python on PATH, and variables that would derail a non-isolated interpreter.
USER_ENV = {
    "PATH": os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32"),
    "PYTHONHOME": r"C:\nonexistent",
    "PYTHONPATH": r"C:\nonexistent",
}


@pytest.fixture(scope="session")
def built(tmp_path_factory):
    """(version directory, launcher directory), as the developer's computer builds them."""
    tmp = tmp_path_factory.mktemp("build")
    project = tmp / "project"
    (project / "src" / "blackbox_mcp").mkdir(parents=True)
    (project / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    (project / "config.default.toml").write_text("[core]\nhttp_port = 0\n", encoding="utf-8")
    (project / "src" / "blackbox_mcp" / "__init__.py").write_text(TOOLS, encoding="utf-8")
    subprocess.run([os.environ.get("UV", "uv"), "lock"], cwd=project, check=True)
    build_launcher(project, tmp / "launcher")
    return build_version(project, tmp / "versions"), tmp / "launcher"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Install:
    """An install root: `launcher\\` plus whatever versions the test adds."""

    def __init__(self, root: Path, package: Path):
        self.root = root
        self.package = package
        self.processes: list[subprocess.Popen] = []
        self.cwd = root.parent / "client-cwd"
        # The client picks the cwd: a project lying there must not be picked up.
        self.cwd.mkdir()
        (self.cwd / "pyproject.toml").write_text("not even toml", encoding="utf-8")

    def add_version(self, version: str, register: str = "register", core: str = "") -> Path:
        """Copy the built package in as `versions\\<version>`, on a free HTTP port.

        `register` names the hook in the black-box tools; `core` adds lines to `[core]`.
        """
        target = self.root / "versions" / version
        shutil.copytree(self.package, target)
        pyproject = target / "pyproject.toml"
        text = pyproject.read_text(encoding="utf-8")
        pyproject.write_text(text.replace('"1.0.0"', f'"{version}"'), encoding="utf-8")
        self.set_register(version, register)
        self.port = free_port()
        (target / "config.default.toml").write_text(
            f"[core]\nhttp_port = {self.port}\n{core}\n", encoding="utf-8"
        )
        return target

    def set_register(self, version: str, register: str) -> None:
        pyproject = self.root / "versions" / version / "pyproject.toml"
        text = pyproject.read_text(encoding="utf-8")
        text = re.sub(r'(register = "blackbox_mcp:)\w+', rf"\g<1>{register}", text)
        pyproject.write_text(text, encoding="utf-8")

    def run(self, *args: str) -> subprocess.CompletedProcess:
        """One whole start through the launcher, for a client that has nothing to say."""
        pipe = subprocess.PIPE
        process = self.popen(*args, stdin=subprocess.DEVNULL, stdout=pipe, stderr=pipe)
        out, err = process.communicate(timeout=60)
        return subprocess.CompletedProcess(process.args, process.returncode, out, err)

    # What the launcher goes by and leaves behind. Installed launchers freeze these names.
    def healthy(self, version: str) -> bool:
        return (self.root / "versions" / version / "healthy").is_file()

    def failures(self, version: str) -> int:
        path = self.root / "state" / "failed" / version
        return len(path.read_text(encoding="utf-8").splitlines()) if path.is_file() else 0

    def bad(self, version: str) -> bool:
        return (self.root / "state" / "bad" / version).is_file()

    def command(self, *args: str) -> list[str]:
        """The fixed command a user registers in the MCP client."""
        launcher = self.root / "launcher"
        return [str(launcher / "python.exe"), str(launcher / "launcher.py"), *args]

    def popen(self, *args: str, **kwargs) -> subprocess.Popen:
        env = {**os.environ, **USER_ENV}
        env.pop("LOCAL_MCP_HOME", None)  # the developer's own must not leak into the install
        process = subprocess.Popen(self.command(*args), cwd=self.cwd, env=env, **kwargs)
        self.processes.append(process)
        return process

    def kill_tree(self, process: subprocess.Popen) -> None:
        """Kill the launcher and its server; killing the launcher alone leaves the latter."""
        if process.poll() is None:
            command = ["taskkill", "/T", "/F", "/PID", str(process.pid)]
            subprocess.run(command, check=False, capture_output=True)
            process.wait()

    def stdio_client(self, mode: str = "legacy") -> Client:
        command, *args = self.command()
        server = StdioServerParameters(command=command, args=args, env=USER_ENV, cwd=self.cwd)
        return Client(server, mode=mode)


@pytest.fixture
def install(built, tmp_path):
    package, launcher = built
    shutil.copytree(launcher, tmp_path / "root" / "launcher")
    install = Install(tmp_path / "root", package)
    yield install
    for process in install.processes:
        install.kill_tree(process)
