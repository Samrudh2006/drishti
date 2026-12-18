"""The session's half of the parallel lane: which ask runs where, and what it costs.

The lane's own tests pin the running. These pin the wiring he asked for on Dec 16:
one utterance with several asks puts the file ones on the road at once, keeps the
screen ones in the queue in the order they were said, and does not make the screen
task wait for a document it has nothing to do with.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from drishti.config import Config
from drishti.server.session import Session


@pytest.fixture()
def session(tmp_path: Path) -> Session:
    cfg = Config(provider="fake:demo", decider="fake", data_dir=str(tmp_path))
    made = Session(cfg)
    made.start_capture = lambda op: None  # type: ignore[assignment]
    return made


def a_brain(started: list[tuple[str, float]], *, answer: bool = True):
    """A brain whose direct lane records when each ask started."""

    class Brain:
        async def direct(self, goal: str):
            started.append((goal, asyncio.get_running_loop().time()))
            await asyncio.sleep(0.15)
            return {"ok": True, "summary": f"did {goal}"} if answer else None

        async def run(self, task: str):  # the screen path: never taken in these tests
            raise AssertionError("the screen lane must not be reached from the parallel test")

    return lambda *args, **kwargs: Brain()


def test_two_file_asks_start_at_the_same_time(session: Session) -> None:
    started: list[tuple[str, float]] = []
    session.brain = a_brain(started)  # type: ignore[assignment]

    async def go():
        out = await session.start("make me a docx about tea, then make me a sheet about rent", user=True)
        await session.parallel().wait(2)
        return out

    out = asyncio.run(go())
    assert out["title"] == "make me a docx about tea"
    assert len(started) == 2
    # Both began before either finished: the gap is far smaller than one ask.
    assert abs(started[0][1] - started[1][1]) < 0.1
    assert {t.title: t.status for t in session.tasks.list()} == {
        "make me a docx about tea": "done",
        "make me a sheet about rent": "done",
    }


def test_a_file_ask_does_not_wait_behind_the_screen_task(session: Session) -> None:
    started: list[tuple[str, float]] = []
    planned: list[str] = []
    session.brain = a_brain(started)  # type: ignore[assignment]

    async def fake_plan(b, t, routine=None):
        planned.append(t.title)
        await asyncio.sleep(0.05)

    session.plan = fake_plan  # type: ignore[assignment]

    async def go():
        out = await session.start("make me a docx about tea, then click the save button", user=True)
        await session.parallel().wait(2)
        if session.job is not None:
            await session.job
        return out

    out = asyncio.run(go())
    assert planned == ["click the save button"]  # the screen task is the one planned
    assert out["title"] == "click the save button"
    assert [goal for goal, _ in started] == ["make me a docx about tea"]
    assert session.tasks.list("done")[0].title == "make me a docx about tea"


def test_a_screen_ask_is_not_put_on_the_parallel_lane(session: Session) -> None:
    started: list[tuple[str, float]] = []
    planned: list[str] = []
    session.brain = a_brain(started)  # type: ignore[assignment]

    async def fake_plan(b, t, routine=None):
        planned.append(t.title)

    session.plan = fake_plan  # type: ignore[assignment]

    async def go():
        await session.start("click the save button, then scroll down", user=True)
        if session.job is not None:
            await session.job

    asyncio.run(go())
    assert started == []
    assert planned == ["click the save button"]
    assert [t.title for t in session.tasks.list("queued")] == ["scroll down"]


def test_while_the_screen_is_busy_a_file_ask_starts_now(session: Session) -> None:
    started: list[tuple[str, float]] = []
    session.brain = a_brain(started)  # type: ignore[assignment]

    async def forever() -> None:
        await asyncio.sleep(30)

    async def go():
        session.job = asyncio.ensure_future(forever())
        try:
            out = await session.start("make me a docx about tea, then click the save button", user=True)
        finally:
            session.job.cancel()
        await session.parallel().wait(2)
        return out

    out = asyncio.run(go())
    assert [goal for goal, _ in started] == ["make me a docx about tea"]
    assert out["title"] == "click the save button"
    assert session.tasks.active().title == "click the save button"
    assert session.tasks.list("done")[0].title == "make me a docx about tea"


def test_an_ask_the_direct_lanes_decline_is_queued_not_dropped(session: Session) -> None:
    started: list[tuple[str, float]] = []
    planned: list[str] = []
    session.brain = a_brain(started, answer=False)  # type: ignore[assignment]

    async def fake_plan(b, t, routine=None):
        planned.append(t.title)

    session.plan = fake_plan  # type: ignore[assignment]

    async def go():
        await session.start("make me a docx about tea, then click the save button", user=True)
        await session.parallel().wait(2)
        if session.job is not None:
            await session.job

    asyncio.run(go())
    assert planned == ["click the save button"]
    queued = [t.title for t in session.tasks.list("queued")]
    assert queued == ["make me a docx about tea"]  # back in the queue, not lost


def test_a_file_ask_in_flight_is_not_the_screen_task(session: Session) -> None:
    started: list[tuple[str, float]] = []
    session.brain = a_brain(started)  # type: ignore[assignment]

    async def go():
        await session.start("make me a docx about tea, then make me a sheet about rent", user=True)
        # Nothing on the screen is running, so a new instruction is not refused as busy;
        # the file asks are counted by the lane, not by the screen's single turn.
        assert session.turn_busy() is False
        assert session.parallel().busy == 2
        await session.parallel().wait(2)

    asyncio.run(go())
