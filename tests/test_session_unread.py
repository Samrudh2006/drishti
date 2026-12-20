"""A screen that could not be read is not a screen with nothing on it.

The session used to build its reader with no deadline at all, so the deadline the reader
supports was dead code in the shipped product, and a read that never answered hung the
plan. Now a timeout is its own answer: `elements_unread`, one retry on the plan path,
and no retry while the reader is degraded - because a degraded reader's retry costs the
same wait again.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from drishti.server.session import ACTION_READ_S, PLAN_READ_S, Session
from drishti.structure.reader_worker import Worker
from drishti.structure.uia_win import UiaTimeout


class FakeSession(SimpleNamespace):
    """Only the attributes refresh_elements touches before it gives up."""

    def __init__(self, reads: list[Any], reader: Any = None) -> None:
        super().__init__(
            same_machine=True,
            platform="windows",
            ring=SimpleNamespace(newest=lambda: object()),
            elements_unread=None,
            # The real session always has its element store; refresh_elements reads
            # `count` from it and writes `note` to it when a read does not answer.
            elements=SimpleNamespace(note="", count=0),
            _element_reader=reader,
        )
        self.reads = reads
        self.calls = 0

    def _elements_read(self, *, force: bool = False) -> list[Any]:
        self.calls += 1
        outcome = self.reads[min(self.calls, len(self.reads)) - 1]
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def test_a_timeout_is_retried_once_and_then_named_as_unread() -> None:
    session = FakeSession([UiaTimeout("no answer"), UiaTimeout("no answer")])
    Session.refresh_elements(session)  # type: ignore[arg-type]
    assert session.calls == 2, "the plan path retries once"
    assert session.elements_unread is True, "an unread screen has to be its own answer"


def test_a_degraded_reader_is_not_retried() -> None:
    worker = Worker(degraded_s=60.0)
    held = __import__("threading").Event()
    try:
        assert worker.submit(lambda: held.wait(5.0), 0.02).state == "timeout"
        session = FakeSession([UiaTimeout("no answer")], reader=SimpleNamespace(_worker=worker))
        Session.refresh_elements(session)  # type: ignore[arg-type]
        assert session.calls == 1, "a degraded reader was retried, paying the wait twice"
        assert session.elements_unread is True
    finally:
        held.set()
        # The worker is this test's own: a thread with nothing left to do waits on its
        # queue for ever, and the suite's thread audit counts it against this test.
        worker.stop()


def test_the_two_deadlines_are_the_ones_we_meant() -> None:
    assert PLAN_READ_S == 2.0
    assert ACTION_READ_S == 1.0
    assert ACTION_READ_S < PLAN_READ_S, "the action path must not wait longer than a plan"
