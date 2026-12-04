"""Install, or reinstall, on a user's computer.

Copied into the installer package next to `launcher\\` and `version.zip`, and run by its
`install.cmd` with the package's own Python. So: standard library only, one file.

A reinstall keeps `config`, `data`, `logs`, `state` and the installed versions, replaces the
launcher, and adds the packaged version only if it is newer than all installed ones and the
launcher would run it (not marked bad while another version works).
"""

import argparse
import contextlib
import ctypes
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
import traceback
import zipfile
from pathlib import Path
from typing import NamedTuple

PACKAGE = Path(__file__).resolve().parent
SELF_CHECK_TIMEOUT = 180  # seconds; a first start can be slow while antivirus scans
# What a version number looks like. The launcher, which stands alone, has its own copy.
VERSION = r"\d+(?:\.\d+)*"

# Run by the installed version's Python, which has pywin32: the standard library has no way to
# write a .lnk file.
CREATE_SHORTCUT = """\
import sys
import local_mcp_core  # makes pywin32 importable in the embeddable runtime
import win32com.client
path, target, arguments, directory = sys.argv[1:]
link = win32com.client.Dispatch("WScript.Shell").CreateShortcut(path)
link.TargetPath, link.Arguments, link.WorkingDirectory = target, arguments, directory
link.Save()
"""

# Everything after the busy check is one parenthesized block: cmd reads a block whole, so
# `--purge` can delete this very file. Paths are written in, so a copy of it that was moved
# elsewhere cannot delete the folder it lands in. No `(` or `)` in the messages.
UNINSTALL = """\
@echo off
chcp 65001 >nul
rem Removes versions, launcher and state; keeps config, data and logs. --purge removes all.
cd /d "%TEMP%"
set "busy="
rem A running program cannot be opened for writing.
if exist "{root}\\launcher\\python.exe" 2>nul (>>"{root}\\launcher\\python.exe" (call )) || set busy=1
for /d %%v in ("{root}\\versions\\*") do if exist "%%v\\runtime\\python.exe" 2>nul (>>"%%v\\runtime\\python.exe" (call )) || set busy=1
if defined busy (echo 程式正在使用中，沒有刪除任何東西。請先完全關閉 OpenWork 與 HTTP 模式的視窗，再執行一次。& pause & exit /b 1)
if exist "{shortcut}" del /q "{shortcut}"
if /i "%~1"=="--purge" (
  rmdir /s /q "{root}"
  rmdir "{department}" 2>nul
  if exist "{root}" (echo 有些檔案刪不掉，請重新開機後手動刪除 "{root}"& pause & exit /b 1)
  echo 已解除安裝，設定與資料也已刪除。
  pause
  rem This file is gone: `exit /b` would fail on it. `goto` with no label just leaves the script.
  (goto) 2>nul
  ver >nul
) else (
  for %%d in (versions launcher state) do if exist "{root}\\%%d" rmdir /s /q "{root}\\%%d"
  if exist "{root}\\launcher" (echo 有些檔案刪不掉，請重新開機後再執行一次。& pause & exit /b 1)
  if exist "{root}\\versions" (echo 有些檔案刪不掉，請重新開機後再執行一次。& pause & exit /b 1)
  echo 已解除安裝。設定與資料保留在 "{root}"
  echo 要一併刪除請在命令提示字元執行："{root}\\uninstall.cmd" --purge
  pause
  exit /b 0
)
"""


class Busy(Exception):
    pass


class Layout(NamedTuple):
    """Where an installed server's files are."""

    root: Path  # holds `versions` and `launcher`
    home: Path  # holds `config`, `logs` and `state`: the root, unless LOCAL_MCP_HOME moved them

    @property
    def state(self) -> Path:
        return self.home / "state"


def version_key(version: str) -> tuple[int, ...]:
    """The sort key of a version number: 1.10.0 comes after 1.9.0."""
    return tuple(map(int, version.split(".")))


def installed(root: Path) -> list[Path]:
    """The version directories the launcher can run, newest first."""
    found = [
        path
        for path in (root / "versions").glob("*")
        if re.fullmatch(VERSION, path.name) and (path / "runtime" / "python.exe").is_file()
    ]
    return sorted(found, key=lambda path: version_key(path.name), reverse=True)


def skipped(layout: Layout, version: str) -> bool:
    """Marked bad and never healthy: the launcher passes over it while another version can run."""
    healthy = layout.root / "versions" / version / "healthy"
    return (layout.state / "bad" / version).is_file() and not healthy.is_file()


def usable(layout: Layout) -> list[Path]:
    """What the launcher picks from, newest first."""
    present = installed(layout.root)
    return [path for path in present if not skipped(layout, path.name)] or present


def in_use(program: Path) -> bool:
    """Windows refuses to open a running program for writing."""
    try:
        with program.open("r+b"):
            return False
    except FileNotFoundError:
        return False
    except PermissionError:
        return True


def own_code(version_dir: Path, layout: Layout, flag: str) -> dict:
    """The `subprocess` arguments that run the code of the version in `version_dir` with `flag`."""
    return {
        "args": [version_dir / "runtime" / "python.exe", "-m", "local_mcp_core", flag],
        "cwd": layout.root,
        # The version looks for settings and logs where this layout has them.
        "env": {**os.environ, "LOCAL_MCP_HOME": str(layout.home)},
        "stdin": subprocess.DEVNULL,
    }


def communicate_awake(child: subprocess.Popen, seconds: float) -> bytes | None:
    """`child.communicate()`, giving up after `seconds` in which the computer was awake."""
    last = time.monotonic()
    while True:
        try:
            return child.communicate(timeout=1)[0]
        except subprocess.TimeoutExpired:
            # A step much longer than the wait means the computer slept: not counted.
            now = time.monotonic()
            seconds, last = seconds - min(now - last, 2), now
            if seconds <= 0:
                raise


def self_check(version_dir: Path, layout: Layout, log: Path) -> None:
    """Load dependencies, read settings and register tools with that version. Writes no data."""
    with log.open("ab") as output:
        command = own_code(version_dir, layout, "--self-check")
        with subprocess.Popen(**command, stdout=output, stderr=output) as child:
            try:
                communicate_awake(child, SELF_CHECK_TIMEOUT)
            except BaseException:
                child.kill()
                raise
    if child.returncode:
        raise subprocess.CalledProcessError(child.returncode, command["args"])


@contextlib.contextmanager
def staged(root: Path, version: str, package: Path):
    """The version zip `package`, unpacked into `versions\\<version>.partial`.

    That is no version number, so it is never launched. Check it there, then `rename_when_free`
    it into place; whatever is still there afterwards is removed.
    """
    staging = root / "versions" / f"{version}.partial"
    shutil.rmtree(staging, ignore_errors=True)
    try:
        with zipfile.ZipFile(package) as archive:
            archive.extractall(staging)
        # With it, the launcher would never roll this version back.
        (staging / "healthy").unlink(missing_ok=True)
        yield staging
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def rename_when_free(staging: Path, target: Path) -> Path:
    """Put a checked version into place, in one step."""
    if target.exists():  # it has no runtime: left over from a partial deletion
        shutil.rmtree(target)
    for attempt in range(20):
        try:
            return staging.rename(target)
        except PermissionError:  # antivirus may still hold what just ran
            if attempt == 19:
                raise
            time.sleep(0.5)


def add_version(layout: Layout, version: str, log: Path) -> Path:
    """Unpack, self-check, and only then rename: a version that fails never gets launched."""
    with staged(layout.root, version, PACKAGE / "version.zip") as staging:
        self_check(staging, layout, log)
        return rename_when_free(staging, staging.with_name(version))


def desktop() -> Path:
    buffer = ctypes.create_unicode_buffer(260)
    # CSIDL_DESKTOPDIRECTORY: follows a Desktop that was redirected, for example to OneDrive.
    if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buffer):
        return Path.home() / "Desktop"
    return Path(buffer.value)


def create_shortcut(shortcut: Path, root: Path, version_dir: Path, log: Path) -> bool:
    launcher = root / "launcher"
    command = [version_dir / "runtime" / "python.exe", "-c", CREATE_SHORTCUT]
    command += [shortcut, launcher / "python.exe", f'"{launcher / "launcher.py"}" --http', root]
    try:
        with log.open("ab") as output:
            subprocess.run(command, stdout=output, stderr=output, timeout=60, check=True)
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def http_port(root: Path, defaults: dict) -> int:
    """The default port, unless the user has overridden it."""
    try:
        override = tomllib.loads((root / "config" / "config.toml").read_text("utf-8-sig"))
        port = override["core"]["http_port"]
    except (OSError, ValueError, KeyError, TypeError):
        port = None
    return port if type(port) is int and 0 < port < 65536 else defaults["core"]["http_port"]


def install(root: Path, project: dict, defaults: dict, shortcut_dir: Path, log: Path) -> None:
    name, version = project["project"]["name"], project["project"]["version"]
    launcher = root / "launcher"
    if in_use(launcher / "python.exe"):
        raise Busy
    shutil.copytree(PACKAGE / "launcher", launcher, dirs_exist_ok=True)

    shortcut = shortcut_dir / f"{name} (HTTP).lnk"
    paths = {"root": root, "department": root.parent, "shortcut": shortcut}
    paths = {key: str(path).replace("%", "%%") for key, path in paths.items()}
    (root / "uninstall.cmd").write_text(UNINSTALL.format(**paths), encoding="utf-8")

    layout = Layout(root, home=root)
    present = installed(root)
    # The launcher would pass over the packaged version: never claim to have installed that.
    broken = skipped(layout, version) and any(not skipped(layout, p.name) for p in present)
    newer = not present or version_key(version) > version_key(present[0].name)
    added = newer and not broken
    if added:
        running = add_version(layout, version, log)
    else:
        running = usable(layout)[0]
        self_check(running, layout, log)

    command = f"{launcher / 'python.exe'} {launcher / 'launcher.py'}"
    display = project["tool"]["local-mcp"].get("display-name", name)
    print(f"\n安裝完成：{display} {running.name}")
    if broken:
        print(f"注意：安裝包的版本 {version} 在這台電腦上已標記為故障，不會使用它。")
        print("保留原本可用的版本；啟動器已更新。請向開發者索取版本號更高的安裝包。")
    elif not added:
        print(f"安裝包的版本 {version} 沒有比已安裝的新，保留現有版本；啟動器已更新。")
    print("\n下一步：在 MCP client（例如 OpenWork）新增一個本機 MCP server，")
    print("把下面這一行指令貼上，只需要做一次：\n")
    print(f"  {command}\n")
    print("HTTP 模式（需要時才用）：")
    if create_shortcut(shortcut, root, running, log):
        print(f"雙擊桌面捷徑「{shortcut.stem}」啟動，視窗開著的期間可以連線。")
    else:
        print(f"桌面捷徑建立失敗。要啟動時請執行：{command} --http")
    print("MCP client 填這個 URL：\n")
    print(f"  http://127.0.0.1:{http_port(root, defaults)}/mcp\n")
    print(f"解除安裝：執行 {root / 'uninstall.cmd'}")


def main() -> int:
    parser = argparse.ArgumentParser(prog="install.cmd")
    parser.add_argument("--shortcut-dir", type=Path, help="default: the Desktop")
    args = parser.parse_args()
    sys.stdout.reconfigure(errors="replace", line_buffering=True)
    try:
        with zipfile.ZipFile(PACKAGE / "version.zip") as archive:
            project = tomllib.loads(archive.read("pyproject.toml").decode("utf-8"))
            defaults = tomllib.loads(archive.read("config.default.toml").decode("utf-8"))
        name = project["project"]["name"]
        department = project["tool"]["local-mcp"].get("department-folder", "CIM-MCP")
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        print("安裝包不完整或已損壞。請重新取得安裝包，整個解壓縮後再試一次。")
        print(f"（{error}）")
        return 1

    root = Path(os.environ["LOCALAPPDATA"]) / department / name
    log = root / "logs" / f"install-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(f"installing {name} {project['project']['version']} to {root}\n", "utf-8")
    print(f"正在安裝 {name}，可能需要幾分鐘，請勿關閉視窗...")
    try:
        install(root, project, defaults, (args.shortcut_dir or desktop()).resolve(), log)
    except Busy:
        print("\n啟動器正在使用中，沒有做任何變更。")
        print("請先完全關閉 OpenWork（以及 HTTP 模式的視窗），再執行一次 install.cmd。")
        return 1
    # Whatever goes wrong, the user gets plain words and a log file, not a traceback.
    except Exception:  # noqa: BLE001
        with log.open("a", encoding="utf-8") as output:
            output.write(traceback.format_exc())
        print("\n安裝沒有成功。請把下面這個 log 檔傳給開發者：\n")
        print(f"  {log}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
