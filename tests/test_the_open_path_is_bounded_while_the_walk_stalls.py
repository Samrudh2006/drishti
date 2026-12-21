"""The open path is bounded while the walk stalls, and says so in words.

The fault this file exists for: the walk behind the app index had no deadline, so on a
machine with a large tree it could never finish, and the code that logs only logs when
the walk finishes, so a walk that never finishes said nothing at all. It runs in a
worker rather than on the loop, which is why the rest of the app stayed alive and the
stall never surfaced.

Two halves have to be proved, and only one of them is comfortable. The loop turning
while the walk runs is necessary and it is not the claim: it passes on a session that
answers every request except the one asking for an app, and that is exactly the shape
the fault had. So each test below asserts both halves - a concurrent request answered
*during* the delay, and the open path returning a bounded, honest answer at the end of
it.

The delay is injected, and the walk that honours the deadline is a stand-in for a slow
disk, not for the deadline: that the real walk stops at its deadline is
`tests/test_the_app_index_has_a_budget.py`, and that the open path *hands* it a deadline
is the first test here. A stand-in that made the deadline itself easier to satisfy
would be a lie with a green tick.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from types import SimpleNamespace
from typing import Any


import drishti.server.session as session_module
from drishti import launcher, opening
from drishti.instant import InstantError
from drishti.server.session import Session

CHROME = launcher.AppEntry(name="chrome", target=r"C:\Program Files\Google\Chrome\Application\chrome.exe")
WIBBLEFLOP = "Wibbleflop"


def a_session() -> Session:
    """As much of a session as the index needs, with a data folder that does not exist."""
    session = Session.__new__(Session)
    session.cfg = SimpleNamespace(data_dir=None)
    session._apps = None
    session._deep_done = False
    session.open_said = ""
    return session


def a_slow_disk(seconds: float, seen: list[float | None]) -> Any:
    """A scan that answers the way a slow disk with a deadline answers: late, but not later.

    It sleeps until the deadline it was given and returns what it reached, with a report
    that names the tree it did not finish. Given no deadline it sleeps the whole
    `seconds`, which is the fault this file exists for.
    """

    def scan_windows(
        *,
        budget_s: float | None = launcher.SCAN_BUDGET_S,
        roots: tuple[str, ...] | None = None,
        should_stop: Any = None,
    ) -> list[launcher.AppEntry]:
        seen.append(budget_s)
        waited = float(seconds) if budget_s is None else min(float(seconds), float(budget_s))
        time.sleep(waited)
        launcher._LAST_SCAN = launcher.ScanReport(  # noqa: SLF001 - the walk's own report
            seconds=waited, entries=1, unfinished=(r"C:\Program Files",)
        )
        return [CHROME]

    return scan_windows


def test_the_quick_walk_is_given_a_deadline(monkeypatch: Any) -> None:
    """The walk `open <app>` waits on is the one that used to run with no deadline at all."""
    seen: list[float | None] = []

    def scan_windows(
        *, budget_s: float | None = launcher.SCAN_BUDGET_S, roots: Any = None, should_stop: Any = None
    ) -> list[launcher.AppEntry]:
        seen.append(budget_s)
        return [CHROME]

    monkeypatch.setattr(launcher, "scan_windows", scan_windows)
    monkeypatch.setattr(launcher.sys, "platform", "win32")
    opening._cache.clear()

    opening.app_index(quick=True)

    assert seen == [Session.APP_INDEX_QUICK_BUDGET_S], (
        "the quick walk must be handed a deadline: `budget_s=None` is the unbounded walk the "
        f"open path used to stall in. Got {seen}"
    )


def test_a_stalled_walk_is_answered_during_it_and_bounded_at_the_end_of_it(monkeypatch: Any) -> None:
    """Both halves, in one run: the loop turns, and the answer is bounded and honest.

    The disk is made to want three seconds and the walk is given a quarter of one. A
    session that answers while the loop turns but never returns from the open is the
    fault, and it fails the second assertion; a session that returns fast by not walking
    at all fails the first, because the walk's deadline is the only thing that ended the
    wait.
    """
    seen: list[float | None] = []
    # The stand-in sets the walk's own report global; pinned here so this test leaves the
    # module exactly as it found it and a later test cannot read a list it did not build.
    monkeypatch.setattr(launcher, "_LAST_SCAN", launcher._LAST_SCAN)
    monkeypatch.setattr(launcher, "scan_windows", a_slow_disk(3.0, seen))
    monkeypatch.setattr(launcher.sys, "platform", "win32")
    monkeypatch.setattr(opening, "APP_CACHE_SECONDS", 0.0)
    monkeypatch.setattr(Session, "APP_INDEX_QUICK_BUDGET_S", 0.25)
    opening._cache.clear()

    said: list[str] = []
    monkeypatch.setattr(session_module, "log", said.append)
    session = a_session()

    ticks = 0
    answered: list[str] = []

    async def a_request_that_must_be_answered_while_the_walk_runs() -> None:
        nonlocal ticks
        for _ in range(40):
            await asyncio.sleep(0.005)
            ticks += 1
            if ticks == 2:
                # The other request the loop has to serve while the open waits: a cached
                # name, answered from the list already in hand.
                answered.append("ticked")

    async def the_task_path() -> tuple[str, str]:
        counter = asyncio.create_task(a_request_that_must_be_answered_while_the_walk_runs())
        started = time.monotonic()
        try:
            # `open_target` is synchronous and is what the line handler calls, so it runs
            # in a worker exactly as the product runs it.
            refusal = await asyncio.to_thread(the_open_call, session)
        finally:
            counter.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await counter
        return refusal, f"{time.monotonic() - started:.2f}"

    refusal, elapsed = asyncio.run(the_task_path())

    # Half one: the loop was turning while the walk ran. Without this the rest would pass
    # on a session that blocks, which is what the fault looked like.
    assert ticks >= 2, "the loop did not turn while the walk was running"
    assert answered, "no other request was answered during the wait"
    # Half two: the open path came back, inside a bound the deadline set rather than the
    # disk's three seconds, and it did not claim the app is not there.
    assert float(elapsed) < 2.0, f"the open path waited {elapsed}s for a walk given 0.25s"
    assert "not in the list" in refusal or "could not find" in refusal, refusal
    assert "no such app" not in refusal.lower(), f"a short list was reported as a missing app: {refusal}"
    assert seen == [0.25], f"the walk was given {seen}, not the deadline"
    # And the wait was visible: a line before the read, not only a line after it.
    assert any("Start Menu" in line for line in said), f"the wait said nothing: {said}"


def the_open_call(session: Session) -> str:
    """What the line handler does: resolve the name, or read the refusal it raises."""
    try:
        session.open_target(WIBBLEFLOP)
    except InstantError as refusal:
        return str(refusal)
    return ""


def test_a_complete_list_still_says_the_name_is_not_there(monkeypatch: Any) -> None:
    """The honest answer is only honest if the complete case still refuses plainly."""
    monkeypatch.setattr(launcher, "scan_windows", lambda **kwargs: [CHROME])
    monkeypatch.setattr(launcher.sys, "platform", "win32")
    monkeypatch.setattr(
        launcher, "last_scan", lambda: launcher.ScanReport(seconds=0.2, entries=1, unfinished=())
    )
    opening._cache.clear()
    session = a_session()
    session._apps = [CHROME]
    session._deep_done = True

    refusal = the_open_call(session)

    assert refusal, "a name that is not installed must still be refused"
    assert "not in the list" not in refusal, f"a complete list claimed to be short: {refusal}"


def test_the_open_path_names_the_tree_it_did_not_finish(monkeypatch: Any) -> None:
    """A short list's sentence names the trees, so the limit is the lookup and not the app."""
    monkeypatch.setattr(launcher, "scan_windows", lambda **kwargs: [CHROME])
    monkeypatch.setattr(launcher.sys, "platform", "win32")
    monkeypatch.setattr(
        launcher,
        "last_scan",
        lambda: launcher.ScanReport(seconds=8.0, entries=1, unfinished=(r"C:\Program Files",)),
    )
    opening._cache.clear()
    session = a_session()
    session._apps = [CHROME]
    session._deep_done = True

    refusal = the_open_call(session)

    assert r"C:\Program Files" in refusal, refusal
    assert "limit of the lookup" in refusal, refusal
