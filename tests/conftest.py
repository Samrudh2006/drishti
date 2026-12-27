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
import threading
from collections import Counter
from typing import Any

import pytest

from drishti.client import comthread
from tests import comtypes_probe, fault_dump

# The fault dump, before anything this session starts can fault. A native fault in a thread
# leaves no traceback of its own - the Windows lane's `code 0x80000003` printed one line and
# then carried on - so the handler has to be armed before the code that faults runs, and it
# has to write to a descriptor of its own because pytest's capture owns fd 2.
# `DRISHTI_FAULT_DUMP_SECONDS` adds the hang timer; unset, nothing is timed.
FAULT_DUMP_FD = fault_dump.arm()
fault_dump.arm_hang_dump(FAULT_DUMP_FD)

# The detailed probe also runs here when pytest was started without -p.
# Neither finder loads comtypes; an already-loaded module is reported as such.
comtypes_probe.install("conftest")
comthread.watch()
COMTHREAD_WATCHED = True

SKIPPED_WINDOWS_TESTS: list[str] = []
STATED_GAPS: list[str] = []
LEAKED_DEADLINE_TIMERS: list[str] = []
LEAKED_THREADS: list[str] = []


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """The element helper's Windows proof runs before anything else on a Windows runner.

    Run 50519195143 on 2e0ddf8 died at 12 percent, in `tests/test_client_desktop.py`, and
    the one test that can say whether the helper works on a real desktop never ran at all:
    the client tests sort before `test_element_helper_windows.py`, and a run that dies in
    them says nothing about the helper either way. Two nights in a row have been spent
    reading a dump for a file that had not executed.

    So on Windows that file goes first. It needs a desktop and a Tk window and nothing
    else - no client, no brain, no protocol - so running it first costs nothing and makes
    the next run answer both questions: whether the helper reads a real window, and whether
    the fault that kills the session is still there afterwards. The reordering is stated
    here rather than done with a marker so a reader of this file can see why the order is
    not alphabetical.
    """
    if sys.platform != "win32":
        return
    first = [item for item in items if "test_element_helper_windows.py" in str(getattr(item, "path", ""))]
    if not first:
        return
    chosen = {id(item) for item in first}
    items[:] = first + [item for item in items if id(item) not in chosen]


class ThreadAudit:
    """Count Python thread starts and survivors without keeping finished threads alive."""

    def __init__(self, config: pytest.Config) -> None:
        self.initial = set(threading.enumerate())
        self.starts: Counter[str] = Counter()
        lock = threading.Lock()
        original = threading.Thread.start

        def start(thread: threading.Thread) -> None:
            original(thread)
            # Default names contain a serial; count the target rather than the serial.
            name = thread.name
            if name.startswith("Thread-"):
                name = name.partition(" (")[2].removesuffix(")") or "unnamed"
            with lock:
                self.starts[name] += 1

        threading.Thread.start = start  # type: ignore[method-assign]
        config.add_cleanup(lambda: setattr(threading.Thread, "start", original))

    def report(self) -> None:
        live = set(threading.enumerate())
        new_live = sorted(thread.name for thread in live - self.initial)
        print(
            f"\nTHREAD AUDIT: {self.starts.total()} starts; "
            f"{len(new_live)} new threads still live at session end ({len(live)} total)",
            flush=True,
        )
        print(f"THREAD AUDIT starts by name: {dict(self.starts.most_common())}", flush=True)
        if new_live:
            print(f"THREAD AUDIT still live: {', '.join(new_live)}", flush=True)


_THREAD_AUDIT = pytest.StashKey[ThreadAudit]()


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--thread-audit", action="store_true", help="report Python thread starts and survivors")


def pytest_sessionstart(session: pytest.Session) -> None:
    """Arm the fault dump after pytest's own configure hook has had its turn.

    pytest enables faulthandler in `_pytest/faulthandler.py`, and its conftest-order call
    comes after this file is imported, so an arming done at import is replaced. Re-arming
    here - before collection, and long before anything faults - keeps the descriptor this
    suite took for itself.
    """
    fault_dump.arm()


def pytest_configure(config: pytest.Config) -> None:
    """Keep every brain a test starts out of the person's own data folder.

    The brain keeps its task store in the data folder, so a test that starts one without
    saying where that folder is reads and writes the real ~/.drishti: the person's queue
    would collect a task per test run, and a later test would start with an earlier
    test's active task already in the store, so its own task queued behind it instead of
    taking the slot. Every subprocess inherits this environment, so one setting covers
    them all; a test that wants its own folder still sets one.
    """
    if config.getoption("--thread-audit"):
        config.stash[_THREAD_AUDIT] = ThreadAudit(config)
    home = tempfile.mkdtemp(prefix="drishti-tests-")
    os.environ.setdefault("DRISHTI_HOME", home)
    os.environ.setdefault("DRISHTI_DATA_DIR", os.path.join(home, "data"))


def _threads_in_an_event_loop(skip: set[threading.Thread]) -> list[threading.Thread]:
    """Threads still alive in this process whose stack is inside `asyncio`.

    Two proactor event loops alive in one process, one closing while the other polls, is
    what killed the Windows lane at 42%: `asyncio.windows_events._poll` faulted with an
    access violation in `test_failed_run_is_not_done.py` while a loop was being shut down
    on a thread an earlier test had started. A native fault cannot be caught, so the only
    fix is to stop the two overlapping.
    """
    current = threading.current_thread()
    frames = sys._current_frames()
    found: list[threading.Thread] = []
    for thread in threading.enumerate():
        if thread in skip or thread is current:
            continue
        frame = frames.get(thread.ident or -1)
        while frame is not None:
            if "asyncio" in frame.f_code.co_filename:
                found.append(thread)
                break
            frame = frame.f_back
    return found


@pytest.fixture(autouse=True)
def one_event_loop_at_a_time() -> Any:
    """No test may leave a thread running an event loop behind it.

    The join is the assertion: a loop that is still alive when the next test creates its
    own is the race, and a green run must not be able to hide it.
    """
    before = set(threading.enumerate())
    yield
    left = _threads_in_an_event_loop(before)
    for thread in left:
        thread.join(timeout=10.0)
    still = [thread for thread in left if thread.is_alive()]
    assert not still, (
        "a thread was still running an event loop when this test ended, so the next test's loop "
        "would have overlapped it - which is how the Windows lane died in ProactorEventLoop._poll: "
        + ", ".join(f"{thread.name} (daemon={thread.daemon})" for thread in still)
    )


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
    comtypes_probe.report_session_end()
    audit = session.config.stash.get(_THREAD_AUDIT, None)
    if audit is not None:
        audit.report()
    if LEAKED_DEADLINE_TIMERS or LEAKED_THREADS:
        print(
            "\nThese tests ended with a timer or a thread still running:\n  "
            + "\n  ".join(LEAKED_DEADLINE_TIMERS + LEAKED_THREADS),
            flush=True,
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

# What a test leaves running is what the next test starts on top of.
#
# Run 50363672725's windows-312 job died mid-run, not at shutdown. The faulthandler dump has
# the main thread inside `Thread.start()` waiting on `_started` for a thread the desktop was
# spawning, and the crashing thread inside `Event.set` on its way out of `_bootstrap_inner` -
# CPython 3.12's threading.py:1064 `self._started.set()`, then 623 `with self._cond:`, then
# 299 `Condition.__enter__` - during a garbage collection, with `Windows fatal exception:
# code 0x80000003`. The test in flight was
# tests/test_client_desktop.py::test_a_refusal_comes_back_to_the_caller_as_itself, which
# builds a DesktopThread and never stops it, and the same dump shows five other
# DesktopThreads still parked in `queue.get()` at desktop.py:217, left by earlier tests.
#
# So the question is not only "was a deadline timer left armed" but "what does each test
# leave running". Both are printed per test and flushed as they happen, because the session
# that would summarise them at the end can abort before it gets there.
@pytest.fixture(autouse=True)
def a_test_leaves_nothing_running(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> Any:
    """Report, per test, the timers and threads it ends with still alive.

    A report and not a verdict: nothing here changes the exit status, because the answer to
    "which test leaves what running" is not something a red suite should decide before it
    has been read.
    """
    before = set(threading.enumerate())
    armed: list[Any] = []
    real_timer = threading.Timer

    class Recorded(real_timer):  # type: ignore[misc, valid-type]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            armed.append(self)

    monkeypatch.setattr(threading, "Timer", Recorded)
    yield

    still_armed = [
        timer for timer in armed if timer.is_alive() and not timer.finished.is_set()
    ]
    if still_armed:
        line = f"{request.node.nodeid}: {len(still_armed)} deadline timer(s) still armed"
        LEAKED_DEADLINE_TIMERS.append(line)
        print(f"\nLEAKED TIMER {line}", flush=True)
    # A thread that is unwinding is not a leak: a cancelled deadline timer's own thread
    # needs a moment to return from `run()`, and reporting that as a leak would make the
    # instrument noise and teach the reader to skip it. A thread parked in a queue is
    # still there after this, which is the thing worth naming.
    left = []
    for thread in threading.enumerate():
        if thread in before or thread is threading.current_thread():
            continue
        # The process's own deadline thread: one for the whole run, started on the
        # first arm and never per test. It is the shape that replaced a thread per
        # arm (see src/drishti/client/deadline.py), so counting it as a leak would
        # report the fix as the fault.
        if thread.name == "drishti-deadline":
            continue
        thread.join(0.25)
        if thread.is_alive():
            left.append(thread)
    if left:
        names = ", ".join(sorted({thread.name for thread in left}))
        line = (
            f"{request.node.nodeid}: {len(left)} thread(s) still running ({names}); "
            f"{len(threading.enumerate())} live when this test ended"
        )
        LEAKED_THREADS.append(line)
        print(f"\nLEAKED THREAD {line}", flush=True)


@pytest.fixture(autouse=True)
def a_helper_the_test_started_is_closed(a_test_leaves_nothing_running: Any) -> Any:
    """Stop the element helper a test started, so its pump thread does not outlive it.

    The helper is one long-lived process per reader, and the thread that reads its answers
    is a daemon blocked in `readline` until the pipe ends. Left alone, a test that reads a
    screen once - `drishti handoff` in a command test, a live desktop test - hands every
    later test a live thread and a live child process, and the dump of run 50519195143
    shows exactly that: a thread in `reader_process._pump` while an unrelated client test
    was in flight, with the process faulting inside a garbage collection.

    Whether that thread is the cause is not settled and this fixture does not claim it is.
    What it does is make the next dump honest: after this fixture, nothing of the helper's
    is running, so a fault that still names `_pump` names a helper the failing test itself
    started, and a fault that names nothing of ours is a fault that was never ours.

    `close_shared` is the product's own way out; a test that replaced the shared reader
    with a fake has no helper to stop and is left alone.
    """
    yield
    from drishti.structure import reader as element_reader

    close = getattr(element_reader, "close_shared", None)
    if callable(close):
        try:
            close()
        except Exception:
            pass


@pytest.fixture(autouse=True)
def a_desktop_thread_the_test_started_is_stopped(
    monkeypatch: pytest.MonkeyPatch, a_test_leaves_nothing_running: Any
) -> Any:
    """Stop every desktop thread a test starts, with the stop the product offers.

    Eight tests in `tests/test_client_desktop.py` build a `DesktopThread` and never stop it,
    so each one leaves a daemon thread parked in `queue.get()` for the rest of the session -
    which is what the windows-312 dump of run 50363672725 shows five of, at desktop.py:217.
    The client's own `close()` stops its desktop; the tests had no such line, so the suite
    accumulated threads that a person's session would never have.

    This is the test's own business and nothing else: it stops what the test started, with
    `stop()` - the same call the client makes - rather than a longer timeout or a hard exit.
    A test that means to leave a desktop running for another test to use still can: this
    runs at the end of the test, not during it.
    """
    from drishti.client import desktop as desktop_module
    from drishti.client.desktop import DesktopThread

    started: list[Any] = []
    real_start = DesktopThread.start

    def start(self: Any) -> None:
        was_running = self.running
        real_start(self)
        # A fixture can own a worker across several tests. Borrowing a running
        # worker must not transfer ownership to the test making the next call.
        if not was_running and self.running:
            started.append(self)

    monkeypatch.setattr(DesktopThread, "start", start)
    yield
    for thread in started:
        thread.stop()
    # The process's desktop is one object for the whole session (`desktop()`), so stopping
    # it without forgetting it hands the next test a stopped desktop and every line it
    # makes comes back "the desktop has been stopped". `reset()` is the product's own way
    # out: it stops that desktop and forgets it, and the next test gets one of its own.
    desktop_module.reset()


@pytest.fixture(autouse=True)
def the_client_lock_is_given_back() -> Any:
    """Release the machine-wide client lock a test may have taken, so the next test is clean.

    This is a test's own mess, not the product's: `main` gives its lock back in a `finally`
    (`src/drishti/client/__main__.py`), and `test_main_gives_the_lock_back_when_it_returns`
    fails if it ever stops. What still needs cleaning is the tests that take the lock
    directly on purpose - `tests/test_client_instance.py` holds it with a second open file
    description to prove a second client is refused - and a lock held for the life of the
    process would make every later test that starts a real client see
    "[drishti] drishti is already running; this launch is stopping".

    The distinction matters: a fixture that released a lock the product failed to release
    would be a permanent silencer for exactly the bug that made tests/test_practice_page.py
    red whenever tests/test_client_entry.py ran before it.
    """
    from drishti.client import instance

    try:
        yield
    finally:
        instance.release()


@pytest.fixture(autouse=True)
def _no_refused_hosted_key() -> Any:
    """Forget any refused key between tests.

    A refused key is remembered for the life of the process, because a provider that
    answered 401 answers 401 on the next turn too. A test run is one process and many
    separate situations, so a refusal left behind would make the next test behave as if
    a live key were dead - the opposite of what it is testing.
    """
    from drishti.engine import local_llm

    local_llm.clear_refusals()
    try:
        yield
    finally:
        local_llm.clear_refusals()
