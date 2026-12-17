"""Windows tests have to run on Windows.

The suite skips some tests with "needs Windows", and CI has a Windows job for
exactly those. A test that skips on the one platform it exists for is worse than
no test: it reads as coverage and is not. So on a Windows runner, a skip whose
test is marked `windows` or whose reason says it needs Windows is recorded here,
and a session that ends with any of them fails and names them.

Off Windows this does nothing at all, which is why it is safe in every run.
"""

from __future__ import annotations

import os
import sys
import tempfile

import pytest

SKIPPED_WINDOWS_TESTS: list[str] = []


def pytest_configure(config: pytest.Config) -> None:
    """Keep every brain a test starts out of the person's own data folder.

    The brain keeps its task store in the data folder, so a test that starts one without
    saying where that folder is reads and writes the real ~/.drishti: the person's queue
    would collect a task per test run, and a later test would start with an earlier
    test's active task already in the store, so its own task queued behind it instead of
    taking the slot. Every subprocess inherits this environment, so one setting covers
    them all; a test that wants its own folder still sets one.
    """
    home = tempfile.mkdtemp(prefix="drishti-tests-")
    os.environ.setdefault("DRISHTI_HOME", home)
    os.environ.setdefault("DRISHTI_DATA_DIR", os.path.join(home, "data"))


def is_windows_only(report: pytest.TestReport) -> bool:
    """A test that is meant to run on Windows, by marker or by its reason."""
    if "windows" in report.keywords:
        return True
    reason = str(report.longrepr)
    return "needs Windows" in reason or "needs a Windows" in reason


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if sys.platform != "win32" or not report.skipped:
        return
    if is_windows_only(report):
        SKIPPED_WINDOWS_TESTS.append(report.nodeid)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    if sys.platform != "win32" or not SKIPPED_WINDOWS_TESTS:
        return
    print(
        "\nThese tests are for Windows and this run skipped them, so the Windows job "
        "proved nothing about them:\n  " + "\n  ".join(sorted(SKIPPED_WINDOWS_TESTS))
    )
    session.exitstatus = pytest.ExitCode.TESTS_FAILED
