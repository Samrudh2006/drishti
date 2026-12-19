"""One worker, reused, with a deadline - and a hang that costs one thread, not one per read.

The reader can be handed a UI Automation call that never returns. These tests are about
what happens to the thread that is stuck in it, because the answer used to be "a new
daemon thread every time", which turns one hung provider into a process that dies slowly.
"""

from __future__ import annotations

import threading
from typing import Any

from drishti.structure.reader_worker import DEGRADED_S, Worker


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
