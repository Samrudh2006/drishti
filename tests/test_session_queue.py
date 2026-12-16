"""One spoken utterance, several instructions: the session queues and runs them in order.

The plan body itself needs a model and a screen, so these tests stub it and
exercise the queue around it: what _enqueue does with the utterance, and what
_run_next_queued does when the first task closes. That is the hook that makes
the queue work in the running app rather than only on the command line.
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
    return Session(cfg)


def test_one_utterance_becomes_two_tasks(session: Session) -> None:
    first = session._enqueue("open chrome, then search flights")
    assert first.title == "open chrome"
    assert first.status == "active"
    assert [task.title for task in session.tasks.list("queued")] == ["search flights"]
    assert [task.title for task in session.tasks.list()] == ["open chrome", "search flights"]


def test_a_single_instruction_stays_one_task(session: Session) -> None:
    first = session._enqueue("click the Save button")
    assert first.title == "click the Save button"
    assert session.tasks.list("queued") == []


def test_splitting_can_be_turned_off(session: Session) -> None:
    session.cfg.queue_split = False
    first = session._enqueue("open chrome, then search flights")
    assert first.title == "open chrome, then search flights"
    assert session.tasks.list("queued") == []


def test_the_queued_task_runs_when_the_first_closes(session: Session) -> None:
    started: list[str] = []

    async def fake_plan(brain, task, routine=None):
        started.append(task.title)

    session.plan = fake_plan  # type: ignore[assignment]
    session.brain = lambda *args, **kwargs: object()  # type: ignore[assignment]

    first = session._enqueue("open chrome, then search flights")
    session.current = first.id
    session.tasks.done(first.id)
    session.current = None

    async def run() -> None:
        await session._run_next_queued()
        if session.job is not None:
            await session.job

    asyncio.run(run())
    assert started == ["search flights"]
    assert session.current == session.tasks.active().id
    assert session.tasks.active().title == "search flights"


def test_a_brain_that_will_not_start_does_not_wedge_the_queue(session: Session) -> None:
    first = session._enqueue("open chrome, then search flights")
    session.current = first.id

    def broken(*args, **kwargs):
        raise RuntimeError("no model")

    session.brain = broken  # type: ignore[assignment]

    async def run() -> None:
        await session._run_next_queued()

    asyncio.run(run())
    assert session.tasks.list("queued") == []
    assert session.tasks.active() is not None
    assert session.tasks.active().id == first.id
    assert session.current == first.id
    assert any("no model" in note for note in session.tasks.notes())


def test_an_empty_queue_is_a_no_op(session: Session) -> None:
    async def run() -> None:
        await session._run_next_queued()

    asyncio.run(run())
    assert session.current is None
    assert session.job is None


def test_a_task_the_user_started_is_still_theirs_when_it_is_re_activated(session: Session) -> None:
    """`receive` looks a task up by the int the client sent, so the set of tasks
    the user started has to hold ints too: a str there would make every
    re-activated task look model-made and the app's memory would drop it.

    `start(..., user=True)` is what adds to the set; it needs a brain, so this
    does what it does to the set and then asks the session to describe the task
    the way a re-activation would.
    """
    first = session._enqueue("open chrome")
    session.user_tasks.add(first.id)  # what start(..., user=True) does
    key = int(str(first.id))  # what receive does with the id the client sent
    assert key in session.user_tasks
    assert session.describe(session.tasks.get(key))["origin"] == "user"
