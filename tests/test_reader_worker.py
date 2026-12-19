"""One worker, reused, with a deadline - and a hang that costs one thread, not one per read.

The reader can be handed a UI Automation call that never returns. These tests are about
what happens to the thread that is stuck in it, because the answer used to be "a new
daemon thread every time", which turns one hung provider into a process that dies slowly.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest

from drishti.structure import reader_worker
from drishti.structure.reader_worker import DEGRADED_S, Worker


@pytest.fixture(autouse=True)
def a_worker_is_stopped_when_the_test_ends(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Every worker this test made is stopped at the end of it.

    A worker with nothing left to do is a thread waiting on its queue for ever, and the
    suite's thread audit counted one per test here. Stopping is the caller's job in the
    product too - the reader that owns the worker stops it - so the tests do what the
    product does instead of relying on the process ending.
    """
    made: list[Worker] = []
    original = reader_worker.Worker.__init__

    def init(self: Worker, *args: Any, **kwargs: Any) -> None:
        original(self, *args, **kwargs)
        made.append(self)

    monkeypatch.setattr(reader_worker.Worker, "__init__", init)
    yield
    for worker in made:
        worker.stop()


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_the_same_thread_answers_every_read() -> None:
    worker = Worker()
    first = worker.submit(lambda: threading.current_thread().name, 1.0)
    second = worker.submit(lambda: threading.current_thread().name, 1.0)
    assert first.ok and second.ok, (first, second)
    assert first.value == "uia-read"
    assert second.value == first.value, "a second read started a second thread"


def test_a_deadline_is_an_answer_and_not_an_exception() -> None:
    worker = Worker(degraded_s=60.0)
    held = threading.Event()
    try:
        outcome = worker.submit(lambda: held.wait(5.0), 0.05)
        assert outcome.state == "timeout", outcome
        assert not outcome.ok
        assert worker.timeouts == 1
        assert worker.degraded(), "a timeout has to make the reader degraded"
    finally:
        held.set()


def test_a_degraded_reader_does_not_submit_at_all() -> None:
    clock = Clock()
    worker = Worker(degraded_s=DEGRADED_S, clock=clock)
    held = threading.Event()
    try:
        assert worker.submit(lambda: held.wait(5.0), 0.05).state == "timeout"
        ran = []
        outcome = worker.submit(lambda: ran.append(1), 0.05)
        assert outcome.state == "degraded", outcome
        assert ran == [], "work ran while the reader was supposed to be degraded"
    finally:
        held.set()


def test_the_window_passes_and_a_fresh_thread_is_used() -> None:
    clock = Clock()
    worker = Worker(degraded_s=60.0, clock=clock)
    held = threading.Event()
    try:
        assert worker.submit(lambda: held.wait(5.0), 0.05).state == "timeout"
        clock.now = 61.0
        assert not worker.degraded()
        outcome = worker.submit(lambda: "read again", 1.0)
        assert outcome.ok and outcome.value == "read again", outcome
    finally:
        held.set()


def test_a_raising_read_comes_back_as_the_error_it_was() -> None:
    worker = Worker()

    def broken() -> Any:
        raise RuntimeError("the window vanished")

    outcome = worker.submit(broken, 1.0)
    assert outcome.state == "error"
    assert isinstance(outcome.error, RuntimeError)
    assert "vanished" in str(outcome.error)


def test_the_worker_is_one_thread_however_many_reads() -> None:
    def readers() -> int:
        return sum(1 for thread in threading.enumerate() if thread.name == "uia-read")

    before = readers()
    worker = Worker()
    for _ in range(20):
        assert worker.submit(lambda: 1, 1.0).ok
    assert readers() == before + 1, "more than one thread for twenty reads"


def test_two_reads_never_overlap() -> None:
    """The desktop lock is what stops two threads being inside user32 at once."""
    from drishti.structure.desktop_lock import DESKTOP

    inside: list[int] = []
    overlaps: list[int] = []

    def work() -> str:
        inside.append(1)
        if len(inside) > 1:
            overlaps.append(len(inside))
        time.sleep(0.05)
        inside.pop()
        return "done"

    workers = [Worker(name=f"uia-read-{n}") for n in range(2)]
    threads = [threading.Thread(target=lambda w=w: w.submit(work, 2.0)) for w in workers]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5.0)
    assert overlaps == [], "two reads were inside the desktop at the same time"
    assert not DESKTOP.locked()


def test_a_wedged_provider_does_not_hold_the_desktop() -> None:
    """The caller takes the lock, so a worker that never answers cannot keep it.

    This is the whole reason the lock is not taken by the worker: taken there, a provider
    stuck inside a COM call would hold it for ever and the watch thread would block for
    exactly as long as the provider did.
    """
    from drishti.structure.desktop_lock import held

    worker = Worker(degraded_s=60.0)
    stuck = threading.Event()
    try:
        assert worker.submit(lambda: stuck.wait(5.0), 0.05).state == "timeout"
        with held(0.5) as got:
            assert got, "the desktop lock was still held after the caller gave up"
    finally:
        stuck.set()


def test_a_reader_that_is_busy_is_not_an_empty_screen() -> None:
    """A caller that could not take the desktop is told so, not handed nothing."""
    from drishti.structure.desktop_lock import DESKTOP

    worker = Worker()
    DESKTOP.acquire()
    try:
        outcome = worker.submit(lambda: "read", 0.05)
        assert outcome.state == "busy", outcome
    finally:
        DESKTOP.release()


def test_a_thread_stuck_in_a_call_that_never_returns_is_not_ended_by_stop() -> None:
    """What `stop()` cannot do, written as a test instead of left as a hope.

    A thread blocked inside a call cannot be killed from Python. The sentinel `stop()`
    queues is consumed only when the call returns, and `join(timeout)` gives up and
    leaves the thread running. So `stop()` ends the workers that come back - the ones
    waiting on the queue, and the abandoned ones once their call returns - and a call
    that never returns keeps its thread until the process ends. The container that can
    actually end it is a child process, because a process can be killed.
    """
    worker = Worker(degraded_s=60.0)
    inside = threading.Event()
    released = threading.Event()

    def work() -> None:
        inside.set()
        released.wait(30.0)

    assert worker.submit(work, 0.02).state == "timeout", "the deadline did not expire"
    assert inside.wait(1.0), "the work never started"
    worker.stop(0.2)
    alive = [thread for thread in threading.enumerate() if thread.name == "uia-read"]
    assert alive, "a thread inside a call that never returns was expected to still be running"
    released.set()
    for thread in alive:
        thread.join(2.0)
    assert not [thread for thread in threading.enumerate() if thread.name == "uia-read"], (
        "once the call returned, the worker should have taken the sentinel and ended"
    )
