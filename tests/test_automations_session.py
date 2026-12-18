"""The session's half of automations: the sentence is saved, the clock submits it.

He asked for automations on Dec 18 ("Also automations undali mawa kavalisinavi").
The module's own tests pin the schedule and the firing. These pin what the session
does with them: a sentence that names a schedule is saved instead of planned, the
file survives the session, and a due automation arrives as an ordinary task that
waits its turn rather than taking the screen.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path

import pytest

from drishti.automations import When
from drishti.config import Config
from drishti.server.session import Session


@pytest.fixture()
def session(tmp_path: Path) -> Session:
    cfg = Config(provider="fake:demo", decider="fake", data_dir=str(tmp_path))
    made = Session(cfg)
    made.start_capture = lambda op: None  # type: ignore[assignment]
    return made


def test_saying_a_schedule_saves_it_instead_of_planning_it(session: Session) -> None:
    planned: list[str] = []

    async def fake_plan(b, t, routine=None):
        planned.append(t.title)

    session.plan = fake_plan  # type: ignore[assignment]

    async def go():
        return await session.start("every morning at 9 open my mail", user=True)

    out = asyncio.run(go())
    assert planned == []  # nothing was planned: it is a schedule, not work to do now
    assert out["state"] == "done"
    saved = session.automations().all()
    assert [item.request for item in saved] == ["open my mail"]
    assert saved[0].when == When("daily", hour=9)
    assert any("it runs every day at 09:00" in note for note in session.tasks.notes())


def test_the_saved_automation_survives_the_session(session: Session, tmp_path: Path) -> None:
    asyncio.run(session.start("every 30 minutes check the build", user=True))
    again = Session(Config(provider="fake:demo", decider="fake", data_dir=str(tmp_path)))
    again.start_capture = lambda op: None  # type: ignore[assignment]
    assert [item.request for item in again.automations().all()] == ["check the build"]


def test_removing_it_by_the_words_he_said(session: Session) -> None:
    asyncio.run(session.start("every morning at 9 open my mail", user=True))

    async def go():
        return await session.start("remove automation open my mail", user=True)

    out = asyncio.run(go())
    assert out["state"] == "done"
    assert session.automations().all() == []
    assert any("removed" in note for note in session.tasks.notes())


def test_a_sentence_that_is_not_a_schedule_is_planned_as_before(session: Session) -> None:
    planned: list[str] = []

    async def fake_plan(b, t, routine=None):
        planned.append(t.title)

    session.plan = fake_plan  # type: ignore[assignment]
    session.brain = lambda *args, **kwargs: object()  # type: ignore[assignment]

    async def go():
        await session.start("click the save button", user=True)
        if session.job is not None:
            await session.job

    asyncio.run(go())
    assert planned == ["click the save button"]
    assert session.automations().all() == []


def test_a_due_automation_arrives_as_a_task_that_waits_its_turn(session: Session) -> None:
    submitted: list[str] = []

    async def fake_start(text, **kwargs):
        submitted.append(text)
        return {"task_id": 7, "state": "queued"}

    session.start = fake_start  # type: ignore[assignment]
    item = session.automations().add("open my mail", When("daily", hour=9))

    ok, summary = asyncio.run(session._fire_automation(item))
    assert ok is True
    assert submitted == ["open my mail"]
    assert "queued as #7" in summary


def test_a_fire_that_could_not_be_submitted_says_why(session: Session) -> None:
    async def fake_start(text, **kwargs):
        raise RuntimeError("no key for that provider")

    session.start = fake_start  # type: ignore[assignment]
    item = session.automations().add("open my mail", When("daily", hour=9))

    ok, summary = asyncio.run(session._fire_automation(item))
    assert ok is False
    assert "no key for that provider" in summary


def test_the_clock_starts_once(session: Session) -> None:
    async def go():
        session._ensure_clock()
        first = session._clock_task
        session._ensure_clock()
        assert session._clock_task is first
        session._ticker.stop()
        first.cancel()
        await asyncio.gather(first, return_exceptions=True)

    asyncio.run(go())


def test_the_file_says_when_the_next_one_is(session: Session) -> None:
    item = session.automations().add("open my mail", When("daily", hour=9), now=datetime(2026, 12, 18, 22, 0))
    assert item.next_run == "2026-12-19T09:00:00"
