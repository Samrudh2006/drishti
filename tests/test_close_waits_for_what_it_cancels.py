"""A close waits for the asks it cancelled, and gives up on one that will not stop.

Upstream's close used to gather the set it had already cancelled, so the wait proved
nothing about the pumps that were still live; 3e3ff81a gathers the live jobs and bounds
the wait with PUMP_CLOSE_WAIT_S, abandoning an overrunning pump instead of blocking
close. Ours had both faults in different places. The lane's asks were cancelled through
a plain callback and never waited for, so a job cancelled mid-write reached `store.stop`
after the store was closed, and the session's own gather had no bound at all, so one
tool that ignored its cancel held the session open for ever.

A close that does not wait loses the row it was telling the truth about; a close that
waits without a bound is a session nobody can shut.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from drishti.config import Config
from drishti.parallel import CLOSE_WAIT_S, ParallelLane
from drishti.server.session import Session


@pytest.fixture()
def session(tmp_path: Path) -> Session:
    cfg = Config(provider="fake:demo", decider="fake", data_dir=str(tmp_path))
    made = Session(cfg)
    made.start_capture = lambda op: None  # type: ignore[assignment]
    return made


def a_lane(session: Session, run_one) -> ParallelLane:
    return ParallelLane(session.tasks, run_one=run_one, on_change=lambda: None)


def test_the_lane_waits_for_an_ask_it_cancelled() -> None:
    """The row's ending is written before cancel_and_wait returns, not after."""
    session = Session(Config(provider="fake:demo", decider="fake", data_dir="."))
    started = asyncio.Event()

    async def run_one(goal: str, task):
        started.set()
        await asyncio.sleep(30)
        return {"ok": True, "summary": "never reached"}

    async def go():
        lane = a_lane(session, run_one)
        rows = lane.start(["make me a docx about tea"])
        await started.wait()
        await lane.cancel_and_wait()
        # Read here, not after the loop closes: the loop's own teardown would cancel
        # the ask and run its handler, which would make this pass without any wait.
        row = session.tasks.get(rows[0].id)
        return row.status if row else "", " ".join(session.tasks.notes(rows[0].id))

    status, notes = asyncio.run(go())
    assert status == "stopped", "the ask was cancelled but its row was never told"
    assert "stopped before it finished" in notes


def test_an_ask_that_ignores_its_cancel_is_abandoned_within_the_bound(capsys) -> None:
    """One ask that will not stop cannot hold the close open."""
    session = Session(Config(provider="fake:demo", decider="fake", data_dir="."))
    started = asyncio.Event()

    async def run_one(goal: str, task):
        started.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            await asyncio.sleep(5)  # ignores the cancel and keeps going
            raise

    async def go():
        lane = a_lane(session, run_one)
        lane.start(["make me a docx about tea"])
        await started.wait()
        began = asyncio.get_running_loop().time()
        await lane.cancel_and_wait(timeout=0.05)
        took = asyncio.get_running_loop().time() - began
        return took

    took = asyncio.run(go())
    assert took < 1.0, f"the close waited {took:.2f}s on an ask that ignores its cancel"
    assert "left behind" in capsys.readouterr().err, "an abandoned ask was not said out loud"


def test_the_session_waits_for_the_lane_before_it_closes_the_store(session: Session) -> None:
    """The order is the whole point: the lane's rows are written while the store is open."""
    order: list[str] = []

    class Lane:
        async def cancel_and_wait(self, timeout: float = CLOSE_WAIT_S) -> None:
            order.append("lane waited")

    session._parallel = Lane()  # type: ignore[assignment]
    closed = session._close_store

    def spy() -> None:
        order.append("store closed")
        closed()

    session._close_store = spy  # type: ignore[assignment]
    asyncio.run(session.close())
    assert order == ["lane waited", "store closed"], order


def test_stop_gives_up_on_a_tool_that_ignores_its_cancel(session: Session) -> None:
    """The same bound on the tool calls `stop` cancels, which used to wait for ever."""

    async def go():
        async def stubborn() -> None:
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                await asyncio.sleep(5)  # ignores the cancel and keeps going
                raise

        job = asyncio.ensure_future(stubborn())
        await asyncio.sleep(0)
        job.cancel()

        class Live:
            def cancel_tools(self):
                return [job]

        session.live = Live()  # type: ignore[assignment]
        began = asyncio.get_running_loop().time()
        await session.stop(False)
        took = asyncio.get_running_loop().time() - began
        return took

    took = asyncio.run(go())
    assert took < CLOSE_WAIT_S + 0.5, f"stop waited {took:.2f}s on a tool that ignores its cancel"
    assert took > CLOSE_WAIT_S - 0.5, f"stop gave up after {took:.2f}s, before the bound it promises"
