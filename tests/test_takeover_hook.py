"""The takeover hook ignores our own input, and nothing else.

The CLI monitor sees every input event on the machine, including the ones this product
just posted. The hook that turns those events into an interruption therefore has to
ignore the marked ones - and only those, because a person typing during one of our
batches sends events without the mark and is the case the whole feature is for.
"""

from __future__ import annotations

from typing import Any

from drishti.cli import watch_user_input
from drishti.engine import inputtag


class Brain:
    def __init__(self) -> None:
        self.takeovers = 0
        self.reasons: list[tuple[str, int | None]] = []

    def interrupt(self, reason: str, keycode: int | None = None) -> None:
        self.takeovers += 1
        self.reasons.append((reason, keycode))


class Loop:
    """A loop that runs the callback now, so the test reads what the hook decided."""

    def call_soon_threadsafe(self, fn: Any, *args: Any) -> None:
        fn(*args)


class Executor:
    user_event_count: Any = None


def hook() -> tuple[Any, Brain]:
    brain = Brain()
    executor = Executor()
    return watch_user_input(brain, executor, Loop()), brain


def test_our_own_marked_input_does_not_stop_the_run() -> None:
    on_user_input, brain = hook()
    on_user_input("key", 65, inputtag.SIGNATURE)
    assert brain.takeovers == 0


def test_the_persons_input_stops_the_run() -> None:
    on_user_input, brain = hook()
    on_user_input("key", 65)
    assert brain.takeovers == 1
    assert brain.reasons[0][0] == "user key"


def test_a_person_typing_during_our_batch_still_stops_it() -> None:
    """Our marked events are ignored one by one; the person's unmarked one is not."""
    on_user_input, brain = hook()
    on_user_input("mouse", None, inputtag.SIGNATURE)
    on_user_input("key", 66)
    on_user_input("key", 67, inputtag.SIGNATURE)
    assert brain.takeovers == 1
    assert brain.reasons == [("user key", 66)]


def test_the_count_the_type_line_reads_is_the_persons_takeovers() -> None:
    brain = Brain()
    executor = Executor()
    watch_user_input(brain, executor, Loop())
    assert executor.user_event_count is not None
    assert executor.user_event_count() == 0
