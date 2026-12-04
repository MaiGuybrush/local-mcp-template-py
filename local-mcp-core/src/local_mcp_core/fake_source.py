"""An update source that reads a local folder, for tests. No network, no authentication.

Chosen with `[update_source] fake_directory = '<folder>'`. The folder holds version packages
`<name>-<version>-win-amd64.zip`, each with `<zip name>.sha256` (`<hex digest>  <zip name>`).
Failures to simulate:

- no newer version, several versions: just the packages that are there
- wrong or missing SHA-256: a wrong or no `.sha256` file
- interrupted download: a file `<zip name>.interrupt`
- the two kinds of error: a file `error` holding `transient` or `permanent`
"""

import re
from pathlib import Path

from .install import VERSION, version_key
from .update_source import DownloadInfo, PermanentError, TransientError

PACKAGE_NAME = re.compile(rf"-({VERSION})-win-amd64\.zip$")


class FakeSource:
    def __init__(self, directory: Path):
        self.directory = directory

    def _packages(self) -> dict[str, Path]:
        error = self.directory / "error"
        if error.is_file():
            kind = error.read_text(encoding="utf-8").strip()
            raised = TransientError if kind == "transient" else PermanentError
            raise raised(f"simulated {kind} error")
        found = self.directory.glob("*.zip")
        return {name[1]: path for path in found if (name := PACKAGE_NAME.search(path.name))}

    def latest_candidate(self, current_version: str) -> str | None:
        current = version_key(current_version)
        newer = [v for v in self._packages() if version_key(v) > current]
        return max(newer, key=version_key, default=None)

    def download_info(self, version: str) -> DownloadInfo:
        if not (package := self._packages().get(version)):
            raise PermanentError(f"no version {version}")
        sidecar = package.with_name(package.name + ".sha256")
        digest = sidecar.read_text(encoding="utf-8").split()[0] if sidecar.is_file() else ""
        return DownloadInfo(version, package.stat().st_size, digest)

    def download(self, info: DownloadInfo, dest: Path, progress) -> None:
        package = self._packages()[info.version]
        interrupt = package.with_name(package.name + ".interrupt").is_file()
        limit = info.size // 2 if interrupt else info.size
        written = 0
        with package.open("rb") as source, dest.open("wb") as target:
            while chunk := source.read(min(1 << 20, limit - written)):
                target.write(chunk)
                written += len(chunk)
                progress(written)
        if interrupt:
            raise TransientError("simulated interrupted download")
