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
from pathlib import Path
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

    def a_walk_that_takes_a_second(**kwargs: Any) -> list[launcher.AppEntry]:
        walked.append(time.monotonic())
        time.sleep(1.0)
        return [CHROME]

    monkeypatch.setattr(launcher, "scan", a_walk_that_takes_a_second)
    # The session asks for the quick walk first, and on Windows that is scan_quick - so a
    # test that patched only scan was answered from the runner's real Start Menu (run
    # 50876130967, shard 3).
    monkeypatch.setattr(launcher, "scan_quick", a_walk_that_takes_a_second)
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

    def a_walk_that_is_counted(**kwargs: Any) -> list[launcher.AppEntry]:
        nonlocal walks
        walks += 1
        return [CHROME, launcher.AppEntry(name="notepad", target="notepad.exe", source="app-paths")]

    monkeypatch.setattr(launcher, "scan", a_walk_that_is_counted)
    monkeypatch.setattr(launcher, "scan_quick", a_walk_that_is_counted)
    opening._cache.clear()

    session = a_session_with_no_index()

    async def twice() -> tuple[list[Any], list[Any]]:
        return await session.app_index_built(), await session.app_index_built()

    first, second = asyncio.run(twice())

    assert [entry.name for entry in first] == ["chrome", "notepad"]
    assert second is first, "the second question walked again instead of reading the index"
    assert walks == 1


def test_two_waiters_share_one_build_and_cancelling_one_does_not_cancel_it(monkeypatch: Any) -> None:
    import threading
    from contextlib import suppress

    release = threading.Event()
    scans: list[int] = []

    def scan(**kwargs: Any) -> list[launcher.AppEntry]:
        scans.append(1)
        assert release.wait(5), "the test did not let the scanner finish"
        return [CHROME]

    monkeypatch.setattr(opening, "_cache", {})
    monkeypatch.setattr(launcher, "scan", scan)
    monkeypatch.setattr(launcher, "scan_quick", scan)
    session = a_session_with_no_index()

    async def wait() -> None:
        one = asyncio.create_task(session.app_index_built())
        two = asyncio.create_task(session.app_index_built())
        try:
            await asyncio.sleep(0)
            one.cancel()
            with suppress(asyncio.CancelledError):
                await one
        finally:
            release.set()
        assert await asyncio.wait_for(two, 5) == [CHROME]
        assert await session.app_index_built() == [CHROME]
        assert scans == [1]

    asyncio.run(wait())


def test_open_task_is_visible_before_the_app_scan_finishes(monkeypatch: Any, tmp_path: Path) -> None:
    import threading

    from websockets.asyncio.server import serve

    from drishti.config import Config
    from drishti.harness import Harness
    from drishti.server import Hub

    release = threading.Event()
    entered = threading.Event()
    original_init = Session.__init__

    def windows_resolution(session: Session, *args: Any, **kwargs: Any) -> None:
        original_init(session, *args, **kwargs)
        session.opens_resolve = True

    def slow_scan(**kwargs: Any) -> list[launcher.AppEntry]:
        entered.set()
        assert release.wait(10), "the test did not let the scanner finish"
        return [launcher.AppEntry("Notepad", "notepad.exe")]

    monkeypatch.setattr(Session, "__init__", windows_resolution)
    monkeypatch.setattr(opening, "_cache", {})
    monkeypatch.setattr(launcher, "scan", slow_scan)
    monkeypatch.setattr(launcher, "scan_quick", slow_scan)

    async def run() -> None:
        hub = Hub(Config(provider="fake:demo", done_needs_change=False, data_dir=str(tmp_path)))
        async with serve(hub.websocket, "127.0.0.1", 0, max_size=8 << 20, origins=[None]) as server:
            port = server.sockets[0].getsockname()[1]
            harness = Harness(f"ws://127.0.0.1:{port}/v1/session", mode="dry-run")
            await harness.open()
            try:
                await harness.frame()
                await harness.say("open Notepad")
                await harness.pump(seconds=3, stop_when=lambda r: bool(r.tasks))
                assert harness.result.tasks, "the task was held behind housekeeping"
                assert harness.result.tasks[-1]["title"] == "open Notepad"
                assert harness.result.tasks[-1]["state"] == "active"
                assert not harness.result.commands, "the open was dispatched before resolving the name"
                assert await asyncio.to_thread(entered.wait, 3)
                release.set()
                await harness.pump(seconds=5, stop_when=lambda r: bool(r.commands))
                assert [cmd["line"] for cmd in harness.result.commands] == ['open "notepad.exe"']
                await harness.pump(seconds=5, stop_when=lambda r: bool(r.done_titles))
                assert harness.result.done_titles == ["open Notepad"]
            finally:
                release.set()
                await harness.close()

    asyncio.run(run())


def test_a_spelled_out_address_needs_no_installed_app_index(monkeypatch: Any) -> None:
    def no_scan(**kwargs: Any) -> Any:
        raise AssertionError("an explicit URL must not scan for installed apps")

    monkeypatch.setattr(opening, "app_index", no_scan)
    session = a_session_with_no_index()
    assert session.open_target("https://example.org/") == "https://example.org/"
