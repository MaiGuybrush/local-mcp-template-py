"""One log file per process in `logs/`; warnings and worse also go to stderr. Never stdout.

Standard library only.
"""

import contextlib
import logging
import os
import re
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import config

log = logging.getLogger(__name__)

_SECRET_NAME = r"(?:api[_-]?key|authorization|token|secret|password)"
# `api_key=x`, `'Authorization': 'Bearer x'` and the like: keeps the name, drops the value.
_SECRET_IN_TEXT = re.compile(
    rf"""(?i)({_SECRET_NAME}["']?\s*[:=]\s*b?["']?(?:(?:bearer|basic)\s+)?)[^\s"',;&}}]+"""
)


class _Masking(logging.Formatter):
    secrets: tuple[str, ...] = ()

    def format(self, record):
        text = super().format(record)
        for secret in self.secrets:
            text = text.replace(secret, "***")
        return _SECRET_IN_TEXT.sub(r"\1***", text)


_formatter = _Masking("%(asctime)s %(levelname)s %(name)s: %(message)s")
_file: RotatingFileHandler | None = None
_core: dict = {}


def _secrets(table: dict):
    """The configured values whose key says they are secret."""
    for key, value in table.items():
        if isinstance(value, dict):
            yield from _secrets(value)
        elif isinstance(value, str) and value and re.search(_SECRET_NAME, key, re.IGNORECASE):
            yield value


def _start(directory: Path) -> None:
    global _file
    directory.mkdir(parents=True, exist_ok=True)
    name = f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}.log"
    _file = RotatingFileHandler(directory / name, encoding="utf-8")
    stderr = logging.StreamHandler(sys.stderr)
    stderr.setLevel(logging.WARNING)
    # Set before the SDK is: its own logging.basicConfig() then does nothing.
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for handler in (_file, stderr):
        handler.setFormatter(_formatter)
        root.addHandler(handler)


def apply(settings: dict) -> None:
    """Take level, rotation, retention and the secrets to mask from the merged settings.

    Does nothing in a process without a log file, such as a test with the in-memory client.
    """
    global _core
    if _file is None:
        return
    _core = settings["core"]
    _formatter.secrets = tuple(sorted(_secrets(settings), key=len, reverse=True))
    level = logging.getLevelNamesMapping().get(_core["log_level"].upper())
    if level is None:
        log.warning("unknown log_level, using INFO")
        level = logging.INFO
    logging.getLogger().setLevel(level)
    _file.maxBytes = _core["log_max_bytes"]
    _file.backupCount = _core["log_backup_count"]
    cleanup()


def cleanup() -> None:
    """Delete logs older than the retention, then the oldest until under the total size.

    Runs at start; call it again at each update check. Best effort: Windows refuses to delete
    a file that a process has open, which is then left for next time.
    """
    if _file is None:
        return
    files = []
    for path in Path(_file.baseFilename).parent.glob("*.log*"):
        with contextlib.suppress(OSError):
            stat = path.stat()
            files.append((stat.st_mtime, stat.st_size, path))
    total = sum(size for _, size, _ in files)
    cutoff = time.time() - _core["log_retention_days"] * 86400
    for mtime, size, path in sorted(files):
        if mtime >= cutoff and total <= _core["log_total_max_bytes"]:
            break
        with contextlib.suppress(OSError):
            path.unlink()
            total -= size


@contextlib.contextmanager
def session(project_dir: Path, mode: str):
    """Log one process from start to stop, with the traceback of whatever ends it."""
    _start(config.home_dir(project_dir) / "logs")
    log.info("starting: mode=%s pid=%d", mode, os.getpid())
    try:
        yield
    except Exception:
        log.exception("server failed")
        sys.exit(1)
    finally:
        log.info("stopped")
