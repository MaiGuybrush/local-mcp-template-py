"""Build what goes onto a user's computer: version directories and the launcher.

Runs on the developer's computer (Windows; needs uv and the internet):

    uv run python -m local_mcp_core.build <project dir> <versions dir>
        [--package <dir>] [--installer <dir> [--keep <n>]]
"""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
import zipfile
from pathlib import Path

from .install import VERSION, version_key

# The embeddable Python by major.minor: the patch version to ship and the SHA-256 of its zip.
# 3.12.10 is the last 3.12 that python.org published Windows binaries for. The hash matches the
# digest in the release's .sigstore bundle.
PYTHONS = {
    "3.12": ("3.12.10", "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"),
}


# The installer package's entry point.
INSTALL_CMD = """\
@echo off
chcp 65001 >nul
if not exist "%~dp0launcher\\python.exe" (echo 請先把整個 zip 解壓縮，再執行 install.cmd。& pause & exit /b 1)
"%~dp0launcher\\python.exe" -X utf8 "%~dp0install.py" %*
set "code=%errorlevel%"
pause
exit /b %code%
"""


def _python(directory: Path) -> str:
    """The major.minor that the pyproject.toml in `directory` requires, if it can be packaged."""
    pyproject = tomllib.loads((Path(directory) / "pyproject.toml").read_text(encoding="utf-8"))
    requires = pyproject["project"].get("requires-python", "")
    match = re.fullmatch(r"\s*==\s*(\d+\.\d+)\.\*\s*", requires)
    if not match or match[1] not in PYTHONS:
        known = " or ".join(f"=={minor}.*" for minor in PYTHONS)
        raise ValueError(f"cannot package requires-python {requires!r}: it must be {known}")
    return match[1]


def embeddable_zip(project_dir: Path) -> Path:
    """The official embeddable Python for that project, downloaded once, verified on every use."""
    version, sha256 = PYTHONS[_python(project_dir)]
    name = f"python-{version}-embed-amd64.zip"
    url = f"https://www.python.org/ftp/python/{version}/{name}"
    cache = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "local-mcp-core" / "cache"
    path = cache / name
    if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == sha256:
        return path
    with urllib.request.urlopen(url, timeout=300) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError(f"SHA-256 mismatch for {url}")
    cache.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(f".{os.getpid()}.partial")
    partial.write_bytes(data)
    os.replace(partial, path)
    return path


def _extract_python(project_dir: Path, destination: Path) -> None:
    with zipfile.ZipFile(embeddable_zip(project_dir)) as archive:
        archive.extractall(destination)


def _uv(project_dir: Path, *args) -> None:
    # stdout stays free for main(), which prints the built directory for scripts to capture.
    command = [os.environ.get("UV", "uv"), *map(str, args)]
    subprocess.run(command, cwd=project_dir, check=True, stdout=sys.stderr)


def build_launcher(project_dir: Path, destination: Path) -> None:
    """Fill `launcher\\`: its own copy of the project's embeddable Python, plus launcher.py.

    `project_dir` is any directory with the project's pyproject.toml, a version directory too.
    """
    _extract_python(project_dir, destination)
    shutil.copy(Path(__file__).with_name("launcher.py"), destination)


def build_version(project_dir: Path, versions_dir: Path) -> Path:
    """Build `<versions_dir>\\<version>\\` from the project's uv.lock. Rebuilding overwrites."""
    project_dir = Path(project_dir).resolve()
    pyproject = tomllib.loads((project_dir / "pyproject.toml").read_text(encoding="utf-8"))
    version = pyproject["project"]["version"]
    # The launcher orders versions with the standard library only, so: dotted numbers.
    if not re.fullmatch(VERSION, version):
        raise ValueError(f"project.version must be dotted numbers such as 1.2.3, got {version!r}")

    minor = _python(project_dir)

    versions_dir = Path(versions_dir).resolve()
    target = versions_dir / version
    staging = versions_dir / f"{version}.partial"  # not a version number: never launched
    shutil.rmtree(staging, ignore_errors=True)
    runtime = staging / "runtime"
    _extract_python(project_dir, runtime)
    # No `import site`: it would also load the user's own %APPDATA% site-packages.
    name = "python" + minor.replace(".", "")
    (runtime / f"{name}._pth").write_text(f"{name}.zip\n.\nLib\\site-packages\n")
    site_packages = runtime / "Lib" / "site-packages"

    install = ["pip", "install", "--python-version", minor]
    install += ["--python-platform", "x86_64-pc-windows-msvc", "--target", site_packages]
    with tempfile.TemporaryDirectory() as tmp:
        requirements = Path(tmp) / "requirements.txt"
        export = ["export", "--quiet", "--locked", "--no-dev", "--no-editable", "--no-emit-project"]
        _uv(project_dir, *export, "--output-file", requirements)
        # uv would reuse a stale build of a core that is a local path dependency.
        _uv(project_dir, *install, "--refresh-package", "local-mcp-core", "-r", requirements)
        _uv(project_dir, "build", "--wheel", "--out-dir", tmp)
        _uv(project_dir, *install, "--no-deps", next(Path(tmp).glob("*.whl")))
    # Script wrappers uv generates: self-made .exe files with build machine paths in them.
    shutil.rmtree(site_packages / "bin", ignore_errors=True)
    # Faster first start. Hash-based and unchecked, because unzipping does not keep mtimes.
    subprocess.run(
        [runtime / "python.exe", "-m", "compileall", "-q"]
        + ["--invalidation-mode", "unchecked-hash", site_packages],
        check=False,  # some dependency shipping a file that does not compile is not our problem
        stdout=subprocess.DEVNULL,
    )
    for name in ("pyproject.toml", "config.default.toml"):
        shutil.copy(project_dir / name, staging)

    if target.exists():
        shutil.rmtree(target)
    staging.rename(target)
    return target


def _stem(version_dir: Path) -> str:
    """`<project>-<version>`, the start of every package's file name."""
    text = (version_dir / "pyproject.toml").read_text(encoding="utf-8")
    project = tomllib.loads(text)["project"]
    return f"{project['name']}-{project['version']}"


def _zip_version(version_dir: Path, target: Path) -> None:
    """Zip root = the version directory's contents."""
    # Without the health marker a version dir gets once it has been run: shipped, it would
    # stop the launcher from ever rolling that version back.
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zipped:
        for path in sorted(version_dir.rglob("*")):
            if path != version_dir / "healthy":
                zipped.write(path, path.relative_to(version_dir))


def build_package(version_dir: Path, destination: Path) -> Path:
    """`<destination>\\<project>-<version>-win-amd64.zip` and `<that>.sha256`: what is uploaded.

    Takes a built version directory. Rebuilding overwrites.
    """
    version_dir = Path(version_dir).resolve()
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / f"{_stem(version_dir)}-win-amd64.zip"
    _zip_version(version_dir, target)
    with target.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    target.with_name(target.name + ".sha256").write_bytes(f"{digest}  {target.name}\n".encode())
    return target


def prune_installers(installer: Path, keep: int) -> None:
    """Keep the `keep` highest versions of this project's installer packages next to `installer`.

    `installer`, the one just built, always stays.
    """
    name = installer.name.removesuffix("-installer.zip").rsplit("-", 1)[0]
    pattern = re.compile(re.escape(name) + rf"-({VERSION})-installer\.zip")
    found = [
        (version_key(m[1]), path)
        for path in installer.parent.iterdir()
        if (m := pattern.fullmatch(path.name))
    ]
    for _, path in sorted(found, reverse=True)[keep:]:
        if path.name != installer.name:
            try:
                path.unlink()
            except OSError as error:  # in use on the shared folder: next release gets it
                print(f"could not remove an old installer package: {error}", file=sys.stderr)


def build_installer(version_dir: Path, destination: Path) -> Path:
    """`<destination>\\<project>-<version>-installer.zip`: what a user unzips and double-clicks.

    Takes a built version directory. Rebuilding overwrites.
    """
    version_dir = Path(version_dir).resolve()
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / f"{_stem(version_dir)}-installer.zip"
    with tempfile.TemporaryDirectory() as tmp:
        package = Path(tmp) / "package"
        build_launcher(version_dir, package / "launcher")
        shutil.copy(Path(__file__).with_name("install.py"), package)
        # CRLF however this file was checked out: cmd misreads LF batch files.
        (package / "install.cmd").write_bytes(INSTALL_CMD.replace("\n", "\r\n").encode("utf-8"))
        # The version stays zipped: unzipping thousands of files with Explorer takes minutes.
        _zip_version(version_dir, package / "version.zip")
        archive = shutil.make_archive(str(Path(tmp) / "installer"), "zip", package)
        # Nobody picking the file up from a shared folder may ever see half of it.
        partial = target.with_name(target.name + ".partial")
        shutil.copyfile(archive, partial)
        os.replace(partial, target)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m local_mcp_core.build")
    parser.add_argument("project_dir", type=Path)
    parser.add_argument("versions_dir", type=Path)
    parser.add_argument(
        "--package",
        type=Path,
        metavar="DIR",
        help="also build the version package and its .sha256 into DIR",
    )
    parser.add_argument(
        "--installer", type=Path, metavar="DIR", help="also build the installer package into DIR"
    )
    parser.add_argument(
        "--keep",
        type=int,
        default=3,
        metavar="N",
        help="installer packages of this project to keep in the --installer DIR (default 3)",
    )
    args = parser.parse_args()
    if args.keep < 1:
        parser.error("--keep must be at least 1")
    # One line per thing built: version directory, version package, installer package.
    version_dir = build_version(args.project_dir, args.versions_dir)
    print(version_dir)
    if args.package:
        print(build_package(version_dir, args.package))
    if args.installer:
        installer = build_installer(version_dir, args.installer)
        print(installer)
        prune_installers(installer, args.keep)


if __name__ == "__main__":
    main()
