"""The self-check's time limit counts only time the computer was awake."""

import itertools
import subprocess
import sys

import pytest

from local_mcp_core import install


def child(code: str) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)


def test_a_sleep_does_not_use_up_the_limit(monkeypatch):
    # Every look at the clock finds that an hour has passed, as after a standby.
    monkeypatch.setattr(install.time, "monotonic", itertools.count(step=3600).__next__)
    process = child("import time; time.sleep(2); print('done')")
    assert install.communicate_awake(process, 60).strip() == b"done"


def test_time_awake_still_runs_out():
    process = child("import time; time.sleep(60)")
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            install.communicate_awake(process, 2)
    finally:
        process.kill()
        process.communicate()
