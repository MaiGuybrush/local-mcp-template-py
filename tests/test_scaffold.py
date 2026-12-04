"""Scaffold and template update, run the way a developer runs them.

uv run --no-project --python 3.12 --with "copier>=9.19" --with pytest pytest tests

The template under test is a temp git repo made from the working tree, holding the template
and the core package like the real one. Its copier.yml points the core package at that repo,
so the generated project depends on the core through the same git + tag + subdirectory form as in
production, without any published tag.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
PUBLIC_REPO = "https://github.com/MaiGuybrush/local-mcp-template-py.git"
UV = os.environ.get("UV") or shutil.which("uv")


def version_of(package: Path) -> str:
    return tomllib.loads((package / "pyproject.toml").read_text("utf-8"))["project"]["version"]


def run(*command, cwd, check=True):
    # Drop the venv this test runs in: uv must use the generated project's own.
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    result = subprocess.run(
        command,
        cwd=cwd,
        env=env,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if check:
        assert result.returncode == 0, f"{command}\n{result.stdout}\n{result.stderr}"
    return result


def commit(repo: Path, message: str):
    run("git", "add", "-A", cwd=repo)
    run("git", "commit", "-q", "-m", message, cwd=repo)


@pytest.fixture(autouse=True)
def isolated_user_settings(tmp_path, monkeypatch):
    """Neither the developer's copier defaults nor git identity may influence a test."""
    settings = tmp_path / "copier-settings.yml"
    settings.write_text("{}\n", "utf-8")
    monkeypatch.setenv("COPIER_SETTINGS_PATH", str(settings))
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.invalid")


@pytest.fixture
def template(tmp_path) -> Path:
    repo = tmp_path / "template-repo"
    ignore = shutil.ignore_patterns(".venv", "__pycache__", ".*_cache", "dist", "tests")
    shutil.copytree(ROOT / "template", repo / "template")
    shutil.copytree(ROOT / "local-mcp-core", repo / "local-mcp-core", ignore=ignore)
    questions = (ROOT / "copier.yml").read_text("utf-8")
    assert f"default: {PUBLIC_REPO}" in questions
    (repo / "copier.yml").write_text(questions.replace(PUBLIC_REPO, repo.as_uri()), "utf-8")
    run("git", "init", "-q", cwd=repo)
    commit(repo, "template")
    # Template tags annotated, core tags lightweight: see README.md.
    run("git", "tag", "-a", "v0.0.1", "-m", "v0.0.1", cwd=repo)
    run("git", "tag", f"core-v{version_of(repo / 'local-mcp-core')}", cwd=repo)
    return repo


def copier(*args, cwd, check=True):
    return run(sys.executable, "-m", "copier", *args, cwd=cwd, check=check)


def scaffold(template: Path, check=True, **answers):
    """`copier copy`."""
    answers = {"project_name": "my-tools", "owner": "dev", **answers}
    destination = template.parent / "generated"
    data = [arg for name, value in answers.items() for arg in ("-d", f"{name}={value}")]
    result = copier(
        "copy", "--defaults", *data, str(template), str(destination),
        cwd=template.parent, check=check,
    )  # fmt: skip
    return destination, result


def check_project(project: Path):
    """What a developer does first: install, test, lint."""
    run(UV, "run", "pytest", "-q", cwd=project)
    run(UV, "run", "ruff", "check", ".", cwd=project)
    run(UV, "run", "ruff", "format", "--check", ".", cwd=project)


def test_generated_project_passes_its_tests(template):
    project, _ = scaffold(template)

    check_project(project)
    pyproject = tomllib.loads((project / "pyproject.toml").read_text("utf-8"))
    assert pyproject["project"]["name"] == "my-tools"
    assert pyproject["project"]["requires-python"] == "==3.12.*"
    assert pyproject["tool"]["local-mcp"] == {
        "register": "my_tools.tools:register",
        "display-name": "my-tools",
        "department-folder": "CIM-MCP",
    }
    assert pyproject["tool"]["uv"]["sources"] == {
        "local-mcp-core": {
            "git": template.as_uri(),
            "subdirectory": "local-mcp-core",
            "tag": f"core-v{version_of(ROOT / 'local-mcp-core')}",
        }
    }


# The upload command `upload_dist.sh` calls, recording what it was given.
FAKE_UPLOAD = """import json
import os
import sys

if __name__ == "__main__":
    record = {"args": sys.argv[1:], "key": os.environ.get("MCP_UPLOAD_KEY")}
    with open("upload-record.json", "w", encoding="utf-8") as file:
        json.dump(record, file)
    sys.exit(int(os.environ.get("FAKE_UPLOAD_EXIT", "0")))
"""


@pytest.fixture
def internal_package(tmp_path) -> str:
    """A stand-in for the internal package, declaring the core by name and version range only."""
    repo = tmp_path / "internal-repo"
    (repo / "src" / "mcp_update_appmanager").mkdir(parents=True)
    (repo / "src" / "mcp_update_appmanager" / "__init__.py").write_text("", "utf-8")
    (repo / "src" / "mcp_update_appmanager" / "upload.py").write_text(FAKE_UPLOAD, "utf-8")
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "mcp-update-appmanager"\nversion = "1.0.0"\n'
        'dependencies = ["local-mcp-core>=0.1,<1"]\n'
        '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n',
        "utf-8",
    )
    run("git", "init", "-q", cwd=repo)
    commit(repo, "package")
    run("git", "tag", "v1.0.0", cwd=repo)
    return f"{repo.as_uri()}@v1.0.0"


def test_generated_project_with_the_internal_package(template, internal_package):
    # The default can come from the developer's copier settings.yml instead of being typed.
    Path(os.environ["COPIER_SETTINGS_PATH"]).write_text(
        f"defaults:\n  internal_package_url: {internal_package}\n", "utf-8"
    )

    project, _ = scaffold(template)

    check_project(project)
    run(UV, "run", "python", "-c", "import mcp_update_appmanager", cwd=project)


DOCS = ("README.md", "docs/DEVELOPING.md", "docs/USER_GUIDE.md")


def test_generated_project_comes_with_its_docs(template):
    project, _ = scaffold(template)

    texts = {name: (project / name).read_text("utf-8") for name in DOCS}
    for name, text in texts.items():
        assert not re.search(r"\{\{|\{%", text), name
    guide = texts["docs/USER_GUIDE.md"]
    assert r"%LOCALAPPDATA%\CIM-MCP\my-tools" in guide
    assert f"http://127.0.0.1:{port_of(project)}/mcp" in guide


def test_copier_update_adds_the_internal_package_later(template, internal_package):
    # The way docs/DEVELOPING.md gives for a project scaffolded without it.
    project, _ = scaffold(template)
    run("git", "init", "-q", cwd=project)
    commit(project, "scaffold")

    copier("update", "--defaults", "-d", f"internal_package_url={internal_package}", cwd=project)

    pyproject = tomllib.loads((project / "pyproject.toml").read_text("utf-8"))
    assert "mcp-update-appmanager" in pyproject["project"]["dependencies"]
    assert pyproject["tool"]["uv"]["sources"]["mcp-update-appmanager"]["tag"] == "v1.0.0"
    assert answers_of(project)["internal_package_url"] == internal_package


def answers_of(project: Path) -> dict[str, str]:
    lines = (project / ".copier-answers.yml").read_text("utf-8").splitlines()
    return dict(line.split(": ", 1) for line in lines if not line.startswith("#"))


def port_of(project: Path) -> int:
    return tomllib.loads((project / "config.default.toml").read_text("utf-8"))["core"]["http_port"]


def test_asks_seven_questions_and_presets_no_host_address(template):
    project, result = scaffold(template)

    answers = answers_of(project)
    port = int(answers.pop("http_port"))
    assert port == port_of(project)
    assert 49152 <= port <= 65535
    assert {name for name in answers if not name.startswith("_")} == {
        "project_name",
        "package_name",
        "description",
        "display_name",
        "upload_host",
        "owner",
        "internal_package_url",
    }
    assert answers["upload_host"] == answers["internal_package_url"] == "''"
    urls = [
        url
        for path in project.rglob("*")
        if path.is_file() and path.name != ".copier-answers.yml"
        for url in re.findall(r"""[a-z+]+://[^\s"'`]+""", path.read_text("utf-8"))
        # The docs show this computer's own address and `<placeholders>`.
        if not re.match(r"[a-z+]+://(127\.0\.0\.1|<)", url)
    ]
    assert urls == [template.as_uri()]  # the core package, rewritten by the fixture
    message = result.stdout + result.stderr
    assert "git init" in message
    assert "git commit" in message


def test_free_text_answers_reach_the_project_unharmed(template):
    text = 'Say "hi" to C:\\tools, 中文說明'

    project, _ = scaffold(
        template, package_name="other_pkg", description=text, display_name=f"<{text}>"
    )

    pyproject = tomllib.loads((project / "pyproject.toml").read_text("utf-8"))
    assert pyproject["project"]["description"] == text
    assert pyproject["tool"]["local-mcp"]["display-name"] == f"<{text}>"
    assert pyproject["tool"]["local-mcp"]["register"] == "other_pkg.tools:register"
    assert (project / "src" / "other_pkg" / "tools" / "hello.py").is_file()


@pytest.mark.parametrize(
    "bad",
    [
        {"project_name": "My Tools"},
        {"project_name": "my_tools"},
        {"package_name": "my-tools"},
        {"owner": " "},
        {"internal_package_url": "https://example.invalid/repo.git"},  # no version tag
    ],
)
def test_rejects_unusable_answers(template, bad):
    project, result = scaffold(template, check=False, **bad)

    assert result.returncode != 0
    assert next(iter(bad)) in result.stdout + result.stderr
    assert not (project / "pyproject.toml").exists()


def test_copier_update_merges_a_template_change(template):
    project, _ = scaffold(template)
    port = port_of(project)
    run("git", "init", "-q", cwd=project)
    run("git", "config", "core.autocrlf", "true", cwd=project)  # the Git for Windows default
    commit(project, "scaffold")
    # A later checkout, e.g. a clone on another machine: line endings now come from git.
    for name in run("git", "ls-files", cwd=project).stdout.splitlines():
        (project / name).unlink()
    run("git", "checkout", "--", ".", cwd=project)
    # The developer's own work, in one place close to what the template is about to change.
    tools = project / "src" / "my_tools" / "tools" / "__init__.py"
    tools.write_text(tools.read_text("utf-8") + "# the developer's own line\n", "utf-8")
    manifest = project / "pyproject.toml"
    manifest.write_text(manifest.read_text("utf-8").replace('"ruff"]', '"ruff", "mypy"]'), "utf-8")
    commit(project, "my work")

    # A new template release: a changed file and a raised core package tag.
    ignore = template / "template" / ".gitignore"
    ignore.write_text(ignore.read_text("utf-8") + "new-in-template/\n", "utf-8")
    questions = (template / "copier.yml").read_text("utf-8")
    current = f"default: core-v{version_of(ROOT / 'local-mcp-core')}"
    assert current in questions
    (template / "copier.yml").write_text(
        questions.replace(current, "default: core-v9.0.0"), "utf-8"
    )
    for name in DOCS:
        source = template / "template" / f"{name}.jinja"
        source.write_text(source.read_text("utf-8") + "\nNew in the docs.\n", "utf-8")
    commit(template, "release")
    run("git", "tag", "-a", "v0.0.2", "-m", "v0.0.2", cwd=template)
    run("git", "tag", "core-v9.0.0", cwd=template)

    copier("update", "--defaults", cwd=project)

    assert "new-in-template/" in (project / ".gitignore").read_text("utf-8")
    assert "# the developer's own line" in tools.read_text("utf-8")
    assert "<<<<<<<" not in manifest.read_text("utf-8")
    pyproject = tomllib.loads(manifest.read_text("utf-8"))
    assert pyproject["tool"]["uv"]["sources"]["local-mcp-core"]["tag"] == "core-v9.0.0"
    assert pyproject["dependency-groups"]["dev"] == ["pytest>=8", "ruff", "mypy"]
    assert port_of(project) == port
    for name in DOCS:
        assert "New in the docs." in (project / name).read_text("utf-8"), name
    # The template tag is recorded, not the core tag sitting on the same commit.
    assert answers_of(project)["_commit"] == "v0.0.2"


def upload_dist(project: Path, **env):
    """`upload_dist.sh` in Git Bash (not WSL's bash), started from outside the project."""
    git = Path(run("git", "--exec-path", cwd=project).stdout.strip()).parents[2]
    drop = ("VIRTUAL_ENV", "INSTALLER_DIR", "INSTALLER_KEEP", "MCP_UPLOAD_KEY")
    environment = {k: v for k, v in os.environ.items() if k.upper() not in (*drop, "PATH")}
    path = os.pathsep.join([str(Path(UV).parent), os.environ["PATH"]])
    return subprocess.run(
        [git / "bin" / "bash.exe", (project / "upload_dist.sh").as_posix()],
        cwd=project.parent,
        env={**environment, "PATH": path, **env},
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def local_settings(project: Path, *lines: str):
    # CRLF, as a Windows editor saves it.
    text = "".join(f"{line}\r\n" for line in lines)
    (project / "upload_dist.local.env").write_bytes(text.encode("utf-8"))


def test_upload_dist_builds_and_uploads(template, internal_package, tmp_path):
    owner = "Team O'Neil $HOME"
    project, _ = scaffold(
        template,
        owner=owner,
        upload_host="upload.example.invalid:8080",
        internal_package_url=internal_package,
    )
    assert b"\r" not in (project / "upload_dist.sh").read_bytes()
    shared = tmp_path / "shared folder 共用"
    shared.mkdir()
    older = [f"my-tools-{v}-installer.zip" for v in ("0.0.2", "0.0.9", "0.0.10")]
    other = "my-tools-extra-0.0.1-installer.zip"  # another project in the same folder
    for name in [*older, other]:
        (shared / name).write_bytes(b"old")
    local_settings(project, f"INSTALLER_DIR='{shared}'", "MCP_UPLOAD_KEY='write-key'")
    run(UV, "lock", cwd=project)  # uv.lock is committed: the script never writes it

    result = upload_dist(project)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "write-key" not in result.stdout + result.stderr
    package = project / "dist" / "my-tools-0.1.0-win-amd64.zip"
    sidecar = package.with_name(package.name + ".sha256")
    digest = hashlib.sha256(package.read_bytes()).hexdigest()
    assert sidecar.read_bytes() == f"{digest}  {package.name}\n".encode()
    with zipfile.ZipFile(package) as zipped:
        names = zipped.namelist()
    assert {"pyproject.toml", "config.default.toml", "runtime/python.exe"} <= set(names)
    assert "healthy" not in names
    # The newest 3 versions of this project, by number; nobody else's files.
    installer = "my-tools-0.1.0-installer.zip"
    assert {p.name for p in shared.iterdir()} == {installer, older[1], older[2], other}
    record = json.loads((project / "upload-record.json").read_text("utf-8"))
    assert record["key"] == "write-key"
    args = record["args"]
    assert args[:-2] == [
        *("--app", "my-tools", "--version", "0.1.0", "--owner", owner),
        *("--host", "upload.example.invalid:8080"),
    ]
    # Relative to the command's working directory, the project.
    assert [(project / a).resolve() for a in args[-2:]] == [package, sidecar]

    # Again, same version: everything is overwritten. No key now, and keep only 1.
    local_settings(project, f"INSTALLER_DIR='{shared}'", "INSTALLER_KEEP=1")

    result = upload_dist(project, FAKE_UPLOAD_EXIT="7")

    assert result.returncode == 7, result.stdout + result.stderr  # the upload command's own
    assert {p.name for p in shared.iterdir()} == {installer, other}
    assert json.loads((project / "upload-record.json").read_text("utf-8"))["key"] is None
    digest = hashlib.sha256(package.read_bytes()).hexdigest()
    assert sidecar.read_text("utf-8").split() == [digest, package.name]


def test_upload_dist_says_what_is_missing(template, tmp_path):
    project, _ = scaffold(template)
    assert "UPLOAD_HOST=''" in (project / "upload_dist.sh").read_text("utf-8")

    result = upload_dist(project)

    assert result.returncode != 0
    assert "set INSTALLER_DIR" in result.stderr

    local_settings(project, f"INSTALLER_DIR='{tmp_path / 'shared'}'")
    # The version raised after the last `uv lock`: stop, rather than release what nobody saw.
    run(UV, "lock", cwd=project)
    manifest = project / "pyproject.toml"
    text = manifest.read_text("utf-8")
    manifest.write_text(text.replace('version = "0.1.0"', 'version = "0.2.0"'), "utf-8")
    lock = (project / "uv.lock").read_bytes()

    result = upload_dist(project)

    assert result.returncode != 0
    assert "uv.lock is out of date" in result.stderr
    assert (project / "uv.lock").read_bytes() == lock
    assert not (project / "dist").exists()
    run(UV, "lock", cwd=project)

    result = upload_dist(project)

    assert result.returncode != 0
    assert "the internal package mcp-update-appmanager is not installed" in result.stderr
    assert "internal_package_url" in result.stderr
    assert not (project / "dist").exists()  # stopped before testing and building
    assert not (tmp_path / "shared").exists()
