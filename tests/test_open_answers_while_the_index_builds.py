"""The session answers while the app index is being built.

An instant "open <app>" line resolves its name against the apps installed on this
machine, and that list is a filesystem walk (src/drishti/launcher.py: the install
roots, the Start Menu, the App Paths key). The walk used to run on the event loop,
inside `open_target`. On a runner with a slow or large tree it outlived the
client's keepalive, so the session was alive and no longer answering, and the
socket closed with 1011 - a run that ended with no traceback, because nothing
raised: the loop was simply not turning.

These tests pin the two halves of the fix: the loop turns while the walk runs, and
the index the walk produced is the real list, with the app still in it.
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
    """A session as far as the index is concerned: no `__init__`, no client.

    `app_index_built` touches two things on `self`, the cached list and the data
    folder, so this is the whole of what it needs. The rest of the session is a
    socket, a capture thread and a task store, and none of them is part of this
    question.
    """
    session = Session.__new__(Session)
    session.cfg = SimpleNamespace(data_dir=None)
    session._apps = None
    return session


def test_the_loop_turns_while_the_app_index_is_built(monkeypatch: Any) -> None:
    """A walk that takes a known second, and a loop asked to answer during it.

    The second is the walk's own, not the machine's: the scan is replaced with one
    that sleeps, so this test says the same thing on a fast box and a slow runner.
    The count is what the keepalive is asking for - the loop turning - and it is
    zero on the code this replaces, because the walk owned the thread.
    """
    walked: list[float] = []

    def a_walk_that_takes_a_second() -> list[launcher.AppEntry]:
        walked.append(time.monotonic())
        time.sleep(1.0)
        return [CHROME]

    monkeypatch.setattr(launcher, "scan", a_walk_that_takes_a_second)
    opening._cache.clear()

    session = a_session_with_no_index()
    ticks = 0

    async def count_the_loop_turning() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.01)
            ticks += 1

    async def build_while_counting() -> list[launcher.AppEntry]:
        counter = asyncio.create_task(count_the_loop_turning())
        try:
            return await session.app_index_built()
        finally:
            counter.cancel()

    apps = asyncio.run(build_while_counting())

    assert walked, "the index was never built, so this test proved nothing"
    assert ticks >= 20, (
        f"the loop turned {ticks} times during a one-second walk: the walk is on the "
        "event loop again, and a client's keepalive would outlast it"
    )
    assert [entry.name for entry in apps] == ["chrome"], "the index came back empty or partial"


def test_the_index_is_the_real_list_and_is_kept(monkeypatch: Any) -> None:
    """The walk still decides what the index holds, and it is built once.

    The fix moves where the walk runs, not what it does: the entries the scan
    returns are the entries the session resolves names against, and the second
    question is answered from the cache rather than by walking again.
    """
    walks = 0

    def a_walk_that_is_counted() -> list[launcher.AppEntry]:
        nonlocal walks
        walks += 1
        return [CHROME, launcher.AppEntry(name="notepad", target="notepad.exe", source="app-paths")]

    monkeypatch.setattr(launcher, "scan", a_walk_that_is_counted)
    opening._cache.clear()

    session = a_session_with_no_index()

    async def twice() -> tuple[list[Any], list[Any]]:
        return await session.app_index_built(), await session.app_index_built()

    first, second = asyncio.run(twice())

    assert [entry.name for entry in first] == ["chrome", "notepad"]
    assert second is first, "the second question walked again instead of reading the index"
    assert walks == 1
