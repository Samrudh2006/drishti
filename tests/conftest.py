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
from typing import Any

import pytest

SKIPPED_WINDOWS_TESTS: list[str] = []
STATED_GAPS: list[str] = []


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


@pytest.fixture(autouse=True)
def a_data_folder_of_its_own(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One data folder per test, not one for the whole run.

    The folder in `pytest_configure` is the floor: a brain a test starts must never
    reach the person's own queue. It is not enough on its own. The served session's
    task store is one file per data folder for the whole process, so with a single
    folder every brain the run started read the queue the earlier tests left behind: a
    task whose session was long gone still held the slot, the next test's task queued
    behind it, and the click it decided was never sent. `tests/test_click_landing.py`
    failed exactly that way when its file ran whole and passed when the test ran alone.

    A per-test folder makes each test's queue its own, which is what a test means by a
    fresh session. The same state in the product is a different question, and the store
    answers it there: a task left behind by a session that is gone is abandoned rather
    than allowed to hold the slot.
    """
    # A folder of its own, made beside the test's own temporary folder rather than
    # inside it: several tests list their tmp_path and count the files they made there.
    home = tmp_path_factory.mktemp("drishti-home")
    monkeypatch.setenv("DRISHTI_HOME", str(home))
    monkeypatch.setenv("DRISHTI_DATA_DIR", str(home / "data"))


def is_windows_only(report: pytest.TestReport) -> bool:
    """A test that is meant to run on Windows, by marker or by its reason."""
    if "windows" in report.keywords:
        return True
    reason = str(report.longrepr)
    return "needs Windows" in reason or "needs a Windows" in reason


# A skip that names a capability this machine does not have is a stated gap, not a quiet one.
# The guard exists to catch a Windows job that proved nothing without saying so; it must not
# fail the job for a test that says exactly what it could not do.
#
# A phrase match alone would be a loophole: any future test could skip with one of these words
# and be waved through, and nobody would have chosen it. So the allowance is BOTH a named list
# of tests and a count of one. A second stated gap is a red, and adding one means editing this
# list with a reason beside it - a rule rather than a habit.
STATED_GAP_TESTS: dict[str, str] = {
    "test_a_short_8_3_name_is_the_same_file": (
        "the runner's workspace volume has 8.3 name generation off, so there is no short name "
        "to read; the portable half of the same property is the hard-link identity test"
    ),
    "test_a_real_excluded_window_reports_itself_capturable_after_a_clear": (
        "this Python has no usable Tcl/Tk runtime, so there is no window to ask whether it can "
        "be excluded from capture. The capability VARIES between runner images - the same tests "
        "were green at 7dc0e84 and red at b9c7c8d - which is why this is an allowance and not a "
        "fix. Do not delete it because it has been quiet for a week. The skip message in "
        "test_overlay.py must keep one of STATED_CAPABILITY's phrases - it says 'Tcl/Tk is "
        "unavailable here' for that reason - or this allowance stops being reachable and the "
        "symptom is a flake, not a failure."
    ),
    "test_the_probe_says_yes_where_ffmpeg_can_burn": (
        "this machine's ffmpeg has no libass, so the probe correctly says no and the test "
        "asserts nothing about the product"
    ),
    "test_captions_are_burned_in_from_a_supplied_file": (
        "the darwin runner's ffmpeg cannot have libass - brew pours it without that "
        "dependency - so this burn can never run there; it runs on windows and linux"
    ),
}
STATED_CAPABILITY = ("is off on this volume", "is unavailable here", "does not have")


def is_allowed_stated_gap(report: pytest.TestReport) -> bool:
    name = report.nodeid.rsplit("::", 1)[-1]
    if name not in STATED_GAP_TESTS:
        return False
    return any(phrase in str(report.longrepr) for phrase in STATED_CAPABILITY)


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if sys.platform != "win32" or not report.skipped:
        return
    if is_windows_only(report):
        SKIPPED_WINDOWS_TESTS.append(report.nodeid)
        if is_allowed_stated_gap(report):
            STATED_GAPS.append(report.nodeid)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    if LEAKED_DEADLINE_TIMERS:
        print(
            "\nThese tests ended with a deadline timer still armed, and a timer that "
            "outlives its process is the Windows trap that killed run 50363672725's "
            "windows-312 job:\n  " + "\n  ".join(LEAKED_DEADLINE_TIMERS)
        )
    if sys.platform != "win32":
        return
    if len(STATED_GAPS) > len(STATED_GAP_TESTS):
        print(
            "\nMore tests skipped for a stated capability gap than are named in "
            f"STATED_GAP_TESTS {sorted(STATED_GAP_TESTS)}:\n  "
            + "\n  ".join(sorted(STATED_GAPS))
        )
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
        return
    if STATED_GAPS:
        name = STATED_GAPS[0].rsplit("::", 1)[-1]
        print(
            f"\n{STATED_GAPS[0]} could not run because this machine does not have the "
            f"capability it needs: {STATED_GAP_TESTS[name]}"
        )
    unexplained = [t for t in SKIPPED_WINDOWS_TESTS if t not in STATED_GAPS]
    if not unexplained:
        return
    print(
        "\nThese tests are for Windows and this run skipped them, so the Windows job "
        "proved nothing about them:\n  " + "\n  ".join(sorted(unexplained))
    )
    session.exitstatus = pytest.ExitCode.TESTS_FAILED

# A deadline timer that outlives the test that armed it is a thread whose only action is
# os._exit(), waiting inside a process that has already finished. Run 50363672725's
# windows-312 job died with `Windows fatal exception: code 0x80000003` in a thread whose
# last frames were `threading.Event.set` inside `_bootstrap_inner` - which is a
# `threading.Timer` finishing or being cancelled - and the suite never reached a summary.
# `Client.close()` disarms the timer, so either a test builds a client and never closes it,
# or the timer is cancelled during interpreter shutdown. This names which.
LEAKED_DEADLINE_TIMERS: list[str] = []


@pytest.fixture(autouse=True)
def a_deadline_timer_does_not_outlive_its_test(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> Any:
    """Record any deadline timer still armed when this test ends.

    A report and not a verdict at the point of the test: the assertion is at the end of
    the session, so one run names every leaking test instead of stopping at the first.
    """
    import threading

    armed: list[Any] = []
    real_timer = threading.Timer

    class Recorded(real_timer):  # type: ignore[misc, valid-type]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            armed.append(self)

    monkeypatch.setattr(threading, "Timer", Recorded)
    yield
    still = [t for t in armed if t.is_alive() and not t.finished.is_set()]
    if still:
        LEAKED_DEADLINE_TIMERS.append(f"{request.node.nodeid} ({len(still)} still armed)")
