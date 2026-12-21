"""A close, as the first thing a session is asked, answers while the index walks.

The open lane builds the app index off the loop before it plans, so an "open" no
longer walks on the loop. The close lane reaches the same index by a different
road: `close_command` resolves the name a close asks for, and it runs on every
turn - it is the parse that decides whether the turn is a close at all. Before
this, the resolve called the synchronous `app_index()`, so a session whose *first*
turn was "close <app>" walked the filesystem on the event loop, which is the same
1011 that took the open lane down.

These tests pin both halves: the walk does not hold the loop, and a turn that is
not a close still builds nothing at all.
"""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace
from typing import Any

from drishti import launcher, opening
from drishti.server.session import Session


CHROME = launcher.AppEntry(
    name="chrome",
    target=r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    source="start-menu",
)


def a_session_with_no_index() -> Session:
    """A session as far as the index is concerned: no `__init__`, no client."""
    session = Session.__new__(Session)
    session.cfg = SimpleNamespace(data_dir=None)
    session._apps = None
    return session


def test_a_close_as_the_first_turn_does_not_hold_the_loop(monkeypatch: Any) -> None:
    """The first turn is a close, the walk takes a known second, the loop must turn.

    The second is the walk's own, not the machine's: the scan is replaced with one
    that sleeps, so the test says the same thing on a fast box and a slow runner.
    """
    walked: list[float] = []

    def a_walk_that_takes_a_second(**kwargs: Any) -> list[launcher.AppEntry]:
        walked.append(time.monotonic())
        time.sleep(1.0)
        return [CHROME]

    monkeypatch.setattr(launcher, "scan", a_walk_that_takes_a_second)
    # The session asks for the quick walk first, which is scan_quick on Windows.
    monkeypatch.setattr(launcher, "scan_quick", a_walk_that_takes_a_second)
    opening._cache.clear()

    session = a_session_with_no_index()
    ticks = 0

    async def count_the_loop_turning() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.01)
            ticks += 1

    async def ask_for_the_close_while_counting() -> Any:
        counter = asyncio.create_task(count_the_loop_turning())
        try:
            return await session.close_command("close chrome")
        finally:
            counter.cancel()

    command = asyncio.run(ask_for_the_close_while_counting())

    assert walked, "the index was never built, so this test proved nothing"
    assert ticks >= 20, (
        f"the loop turned {ticks} times during a one-second walk: the close lane is "
        "building the index on the event loop again"
    )
    assert command is not None, "the close was not recognised, so the walk proved nothing"
    assert command.target == "chrome"


def test_a_turn_that_is_not_a_close_builds_nothing(monkeypatch: Any) -> None:
    """The parse decides first, so the index is not paid for on every turn.

    `close_command` runs on every turn. If the resolve moved ahead of the parse,
    every sentence would walk the disk; this is the test that would notice.
    """
    walked: list[float] = []

    def a_walk_that_must_not_happen() -> list[launcher.AppEntry]:
        walked.append(time.monotonic())
        return [CHROME]

    monkeypatch.setattr(launcher, "scan", a_walk_that_must_not_happen)
    monkeypatch.setattr(launcher, "scan_quick", a_walk_that_must_not_happen)
    opening._cache.clear()

    session = a_session_with_no_index()

    async def a_turn_that_is_not_a_close() -> Any:
        return await session.close_command("what time is it")

    command = asyncio.run(a_turn_that_is_not_a_close())

    assert command is None
    assert walked == [], "a turn that is not a close built the app index"
    assert session._apps is None
