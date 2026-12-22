"""A queued instant command still runs instantly when its turn comes.

An instruction given while another task is running is queued. When the queue reaches
it, the session always planned it with the model - `_run_next_queued` called
`self.plan` and never asked `instant.match` - so "open Calculator" said during another
task was planned, while the same words said to an idle app ran instantly. A person
feels that: one is a fast local action, the other is a model round trip, and in a run
with the change check on the queued one could even end `done` where the idle one ended
`unverified`, because the two lanes disagree about evidence.

Only the fallback changes: an instruction that matches an instant command runs in the
instant lane, and anything that does not match is planned exactly as before.
"""

from __future__ import annotations

import asyncio
from typing import Any

from drishti.server.session import Session


class Task:
    def __init__(self, task_id: int, title: str) -> None:
        self.id = task_id
        self.title = title
        self.status = "queued"


class Store:
    def __init__(self, task: Task) -> None:
        self.task = task
        self.status: str | None = None

    def list(self, _status: str) -> list[Task]:
        return [] if self.status else [self.task]

    def activate(self, _task_id: int) -> Task | None:
        self.status = "active"
        return self.task

    def note(self, _text: str, _task_id: Any) -> None:
        return None

    def done(self, _task_id: Any) -> None:
        self.status = "done"


class Queued(Session):
    """The parts `_run_next_queued` touches, and a record of which lane ran."""

    async def require_consent(self, asking: str = "") -> None:
        """The screen question is not this file's subject, and this fake has no window.

        A real session asks for the instruction it is about to start (and refuses without
        an answer); the lane is what is being measured here, so the question is answered
        for it. `tests/test_consent_covers_only_the_instruction_it_asked.py` holds the
        question itself to account over the real wire.
        """
        return None

    def __init__(self, title: str) -> None:
        self.cfg = type("Cfg", (), {"queue_split": True})()
        self.task = Task(7, title)
        self.tasks = Store(self.task)
        self.state: dict[str, Any] = {}
        self.target_app = ""
        self.last_scroll = None
        self.platform = "windows"
        self.clock = type("Clock", (), {"now": staticmethod(lambda: 0.0)})()
        self.stopped: set[int] = set()
        self.telemetry = None
        self.current: Any = None
        self.job: Any = None
        self.labels: list[str] = []
        self.planned: list[Any] = []
        self.instant: list[Any] = []

    def brain(self, *_args: Any, **_kwargs: Any) -> Any:
        return object()

    async def plan(self, _brain: Any, task: Any, _routine: Any = None) -> Any:
        self.planned.append(task.title)

    async def run_instant(self, task: Any, intent: Any, _decider: Any = None) -> Any:
        self.instant.append((task.title, intent.kind))

    async def label(self, value: Any) -> None:
        self.labels.append(value)


def drive(title: str) -> Queued:
    session = Queued(title)

    async def run() -> None:
        await session._run_next_queued()
        if session.job is not None:
            await session.job

    asyncio.run(run())
    return session


def test_a_queued_instant_command_runs_in_the_instant_lane() -> None:
    session = drive("open Calculator")
    assert session.instant, "a queued instant command was not run instantly"
    assert session.instant[0][0] == "open Calculator", session.instant
    assert not session.planned, f"it was planned instead of run instantly: {session.planned}"


def test_a_queued_instruction_that_is_not_instant_is_still_planned() -> None:
    """The fallback stays: only a command the instant lane knows skips the model."""
    session = drive("find the invoice from March and forward it to Priya")
    assert session.planned, "an instruction the instant lane does not know was not planned"
    assert not session.instant, session.instant
