"""The update source: which versions can be had, and their bytes. Standard library only.

An implementation is registered as an entry point of the group `local_mcp.update_source`:

    [project.entry-points."local_mcp.update_source"]
    <any name> = "<module>:<factory>"

The core calls `factory(app_name, settings)`: `app_name` is the generated project's
distribution name, `settings` the `[update_source]` table of that version's default settings
(users cannot override it). It returns an `UpdateSource`. Install one implementation only;
without one there is no automatic update. The factory is called once per process and should
leave the network to the methods: if it raises, that process never updates.

The methods run on a background thread of a serving server: never write to stdout, and keep
retries and timeouts inside, so that every call ends. Report failures with the two errors
below; the core logs them and tries again at the next check.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from importlib.metadata import entry_points
from pathlib import Path
from typing import Protocol

ENTRY_POINT_GROUP = "local_mcp.update_source"


class UpdateSourceError(Exception):
    """The source could not answer. Never held against a version."""


class TransientError(UpdateSourceError):
    """May well work next time: network trouble, an interrupted download, a server error."""


class PermanentError(UpdateSourceError):
    """Will not go away by itself: no such version, access refused, an unusable answer."""


@dataclass(frozen=True)
class DownloadInfo:
    version: str
    size: int  # bytes
    sha256: str  # hex digest, mandatory: without one the core downloads nothing


class UpdateSource(Protocol):
    def latest_candidate(self, current_version: str) -> str | None:
        """The newest version that may be updated to and is newer than `current_version`."""

    def download_info(self, version: str) -> DownloadInfo: ...

    def download(self, info: DownloadInfo, dest: Path, progress: Callable[[int], None]) -> None:
        """Write the whole package to `dest`, from the start; `progress(bytes written so far)`.

        Only the bytes: checking the hash and putting the version in place is the core's job.
        """


def load(app_name: str, settings: Mapping) -> UpdateSource | None:
    """The source this version is to use, or None when it has none."""
    if directory := settings.get("fake_directory"):  # tests name the fake in the settings
        from .fake_source import FakeSource

        return FakeSource(Path(directory))
    for entry_point in entry_points(group=ENTRY_POINT_GROUP):
        return entry_point.load()(app_name, dict(settings))
    return None
