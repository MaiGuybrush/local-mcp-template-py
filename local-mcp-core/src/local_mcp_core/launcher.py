"""The launcher: run the newest installed version, passing arguments and std handles through.

Installed once as `<root>\\launcher\\launcher.py` and never updated: standard library only, one
file, and everything it relies on (the layout, `python.exe -m local_mcp_core <args>`) is frozen.
stdout belongs to MCP.
"""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def runtimes():
    """The python.exe of every usable version, newest first."""
    found = []
    for version in (ROOT / "versions").glob("*"):
        python = version / "runtime" / "python.exe"
        # Skips build leftovers, and old versions that cleanup could only partly delete.
        if re.fullmatch(r"\d+(\.\d+)*", version.name) and python.is_file():
            found.append((tuple(map(int, version.name.split("."))), python))
    return [python for _, python in sorted(found, reverse=True)]


def main():
    available = runtimes()
    if not available:
        sys.exit(f"no installed version under {ROOT}; please run the installer again")
    sys.exit(subprocess.call([available[0], "-m", "local_mcp_core", *sys.argv[1:]]))


if __name__ == "__main__":
    main()
