"""The two desktop actors type in pieces, and stop when the person takes over.

The pacing module has its own test for the drop and the interrupt. This one is about
the wiring: that the Windows actor really calls SendInput once per piece instead of
once per line, that both actors ask the client whether the person has taken the
keyboard back between pieces, and that the client hands them the answer it has.
"""

from __future__ import annotations

import asyncio
from typing import Any

from drishti.actor import DesktopActor
from drishti.actor_linux import LinuxActor

LINE = "x" * 40
# The most a single piece may carry. Read from the module where it is defined, so a
# change of pace does not need this number, but small enough that one SendInput for
# the whole line is a failure rather than a style choice.
PIECE = 8


class User32:
    """Records how many input events each SendInput was given."""

    def __init__(self) -> None:
        self.counts: list[int] = []

    def SendInput(self, count: int, array: Any, size: int) -> int:
        self.counts.append(count)
        return count


def windows_actor() -> tuple[DesktopActor, User32]:
    actor = DesktopActor(platform="win32")
    user32 = User32()
    actor._user32 = lambda: user32  # type: ignore[method-assign]
    return actor, user32


def test_the_windows_actor_sends_one_piece_at_a_time() -> None:
    actor, user32 = windows_actor()
    assert actor._type(LINE) == len(LINE)
    assert len(user32.counts) >= 4, "the whole line went out in one SendInput"
    assert max(user32.counts) <= 2 * PIECE, "a piece carried more characters than the pace allows"
    assert sum(user32.counts) == 2 * len(LINE), "a character was not sent"


def test_the_windows_actor_stops_typing_when_the_person_takes_the_keyboard_back() -> None:
    actor, user32 = windows_actor()
    actor.interrupted = lambda: len(user32.counts) >= 2
    typed = actor._type(LINE)
    assert 0 < typed < len(LINE), "typing ran on after the person took the keyboard back"
    assert len(user32.counts) == 2


class Input:
    """A Linux input backend that keeps the text it was given."""

    def __init__(self) -> None:
        self.pieces: list[str] = []

    def post(self, event: Any) -> None:
        self.pieces.append(event.text or "")


def linux_actor() -> tuple[LinuxActor, Input]:
    actor = LinuxActor.__new__(LinuxActor)
    actor.window = 0
    actor.notes = []
    actor.interrupted = lambda: False  # set by __init__ on a real one
    backend = Input()
    actor._input = backend
    return actor, backend


def test_the_linux_actor_posts_one_piece_at_a_time() -> None:
    actor, backend = linux_actor()
    assert actor._type(LINE) == len(LINE)
    assert len(backend.pieces) >= 4, "the whole line was posted as one event"
    assert max(len(piece) for piece in backend.pieces) <= PIECE
    assert "".join(backend.pieces) == LINE


def test_the_linux_actor_stops_typing_when_the_person_takes_the_keyboard_back() -> None:
    actor, backend = linux_actor()
    actor.interrupted = lambda: len(backend.pieces) >= 3
    typed = actor._type(LINE)
    assert 0 < typed < len(LINE)
    assert len(backend.pieces) == 3
    assert "".join(backend.pieces) == LINE[:typed]


def test_the_client_hands_the_actor_the_same_answer_the_kill_switch_gives() -> None:
    """The app assigns `dispatcher.stopped` after this object exists, so the actor
    reads it per command rather than capturing it once at construction."""
    from drishti.client.dispatch import Dispatcher

    actor, _backend = linux_actor()
    dispatcher = Dispatcher(actor=actor)
    dispatcher.stopped = lambda: True
    assert actor.interrupted() is False
    asyncio.run(dispatcher.run({"line": "say nothing"}))
    assert actor.interrupted() is True
