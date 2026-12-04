"""Where a server's files live and what its settings say. Standard library only.

Settings are the project's `config.default.toml` with the user's `config/config.toml` on top.
Nothing here ever writes to `config`.
"""

import copy
import logging
import os
import sys
import tomllib
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType

log = logging.getLogger(__name__)

# Beneath every project's defaults, so a project need not list what it does not change.
CORE_DEFAULTS = {
    "core": {
        "ready_timeout_seconds": 15,  # read by the launcher too
        "update_check_interval_seconds": 4 * 60 * 60,
        "http_idle_restart_seconds": 10 * 60,
        "log_level": "INFO",
        "log_max_bytes": 10 * 1024 * 1024,
        "log_backup_count": 3,
        "log_retention_days": 14,
        "log_total_max_bytes": 100 * 1024 * 1024,
    },
    "update_source": {},
    "app": {},
}

_YEAR = 365 * 24 * 60 * 60
# What an override may set the numeric `[core]` keys to; outside it the default stays, so that a
# wrong number never stops the start. The launcher repeats the range of the one it reads.
_OVERRIDE_RANGES = {
    "core.http_port": range(1, 65536),
    "core.ready_timeout_seconds": range(1, _YEAR + 1),
    "core.update_check_interval_seconds": range(1, _YEAR + 1),
    "core.http_idle_restart_seconds": range(1, _YEAR + 1),
    "core.log_max_bytes": range(2**40),
    "core.log_backup_count": range(1001),  # each rotation goes through them all
    "core.log_retention_days": range(36501),
    "core.log_total_max_bytes": range(2**40),
}

# ponytail: one server per process, so the current project and its settings are module state.
_project: Path | None = None
_settings: dict = {}
_ready = False


def installed_version_dir() -> Path | None:
    """The `versions/<version>` directory whose `runtime` is running, when installed."""
    version_dir = Path(sys.prefix).parent
    return version_dir if version_dir.parent.name == "versions" else None


def find_project() -> Path:
    """The installed version directory; from source, the nearest pyproject.toml upwards."""
    if version_dir := installed_version_dir():
        return version_dir
    for directory in (Path.cwd(), *Path.cwd().parents):
        if (directory / "pyproject.toml").is_file():
            return directory
    raise FileNotFoundError(f"no pyproject.toml in {Path.cwd()} or any parent directory")


def home_dir(project_dir: Path) -> Path:
    """The directory that holds `config`, `data`, `logs` and `state`."""
    if home := os.environ.get("LOCAL_MCP_HOME"):
        return Path(home).resolve()
    if version_dir := installed_version_dir():
        return version_dir.parent.parent
    return project_dir / ".dev"


def _merge(defaults: dict, overlay: dict) -> dict:
    """`overlay` on top of `defaults`, key by key through tables; anything else is replaced."""
    merged = dict(defaults)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(defaults.get(key), dict):
            value = _merge(defaults[key], value)
        merged[key] = value
    return merged


def _apply_override(defaults: dict, override: dict, prefix: str = "") -> dict:
    """Like `_merge`, but a user's mistake is dropped with a warning instead of taken over."""
    merged = dict(defaults)
    for key, value in override.items():
        name = prefix + key
        # Warnings name the key, never the value: it may be a secret.
        if name == "update_source":
            log.warning("override of [update_source] ignored: only the defaults may set it")
        elif key not in defaults:
            log.warning("override of %s ignored: no such setting", name)
        elif type(value) is not type(defaults[key]):
            expected = type(defaults[key]).__name__
            log.warning("override of %s ignored: expected %s", name, expected)
        elif name in _OVERRIDE_RANGES and value not in _OVERRIDE_RANGES[name]:
            log.warning("override of %s ignored: out of range", name)
        elif isinstance(value, dict):
            merged[key] = _apply_override(defaults[key], value, f"{name}.")
        else:
            merged[key] = value
    return merged


def _read_override(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError) as error:
        log.warning("whole override file %s ignored: %s", path, error)
        return {}


def use(project_dir: Path) -> dict:
    """Load the settings of `project_dir` and make it the current project, not yet ready."""
    global _project, _settings, _ready
    _ready = False
    shipped = tomllib.loads((project_dir / "config.default.toml").read_text(encoding="utf-8"))
    override = _read_override(home_dir(project_dir) / "config" / "config.toml")
    _project = project_dir
    _settings = _apply_override(_merge(CORE_DEFAULTS, shipped), override)
    return _settings


def mark_ready() -> None:
    """Loading is over and requests are about to be served: `data_dir()` works from here.

    Installed, this also writes the health marker: the launcher waits for it, and never rolls
    back a version that has it. So call this before reading stdin or listening.
    A self-check loads a server without ever calling this.
    """
    global _ready
    if version_dir := installed_version_dir():
        (version_dir / "healthy").touch()  # name frozen: installed launchers look for it
    _ready = True


def data_dir() -> Path:
    """The directory for the project's own data, which updates leave alone.

    Raises until the server is ready, so a version that is rolled back has written nothing.
    Compatibility rule: the previous version must still read and write what is here;
    an incompatible format takes a new file name and keeps the old file.
    """
    if not _ready:
        raise RuntimeError("data_dir() is not available until the server is ready")
    directory = home_dir(_project) / "data"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def current() -> dict:
    """All merged settings, for the core itself. Tools get `settings()`."""
    if _project is None:
        use(find_project())
    return _settings


def settings() -> Mapping:
    """The merged `[app]` section, read-only.

    Compatibility rule: keys are only added, never given a new meaning.
    """
    return MappingProxyType(copy.deepcopy(current()["app"]))
