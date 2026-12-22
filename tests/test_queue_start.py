"""What a queued task leaves behind when it starts, or cannot.

`_run_next_queued` is the hand-off after every ending, so it is where a queued
instruction can be lost: recorded as done without ever running, or left reading
"stopped" while it works.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from drishti.config import Config
from drishti.engine import consent
from drishti.server.session import Session

STOPPED = "stopped"


class Ws:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, message: str) -> None:
        self.sent.append(json.loads(message))


def session(tmp_path: Path) -> Session:
    cfg = Config()
    cfg.data_dir = str(tmp_path / "data")
    cfg.runs_dir = str(tmp_path / "runs")
    cfg.queue_split = True
    (tmp_path / "data").mkdir()
    (tmp_path / "runs").mkdir()
    # A queued instruction asks the screen question before it starts, and this file's
    # client never answers one. A person who has already agreed is the real case that has
    # no question in it, so the answer is kept before the session is built.
    consent.record(cfg)
    return Session(cfg, ws=Ws())


def test_a_queued_task_that_cannot_start_is_stopped_not_done(tmp_path: Path) -> None:
    s = session(tmp_path)
    s.tasks.add("turn the switch on", activate=True)
    queued = s.tasks.add("then open notepad")

    def no_brain(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("the model will not load")

    s.brain = no_brain  # type: ignore[method-assign]
    asyncio.run(s._run_next_queued())

    stored = [t for t in s.tasks.list() if t.id == queued.id][0]
    kinds = [kind for kind, _text, task_id in s.tasks.history if task_id == queued.id]
    assert stored.status == STOPPED, (
        f"a queued task that never started was recorded as {stored.status!r} with history {kinds}: "
        "the store claims it was carried out"
    )
    assert "task_done" not in kinds, kinds
    assert "task_stopped" in kinds, kinds


def test_a_task_that_was_stopped_before_does_not_read_as_stopped_while_it_runs(tmp_path: Path) -> None:
    s = session(tmp_path)
    s.tasks.add("turn the switch on", activate=True)
    queued = s.tasks.add("then open notepad")
    s.stopped.add(queued.id)  # it was cancelled once, then queued again

    s.brain = lambda *_a, **_k: object()  # type: ignore[method-assign]

    async def fake_plan(*_a: Any, **_k: Any) -> None:
        return None

    s.plan = fake_plan  # type: ignore[method-assign]
    asyncio.run(s._run_next_queued())

    state = s.describe([t for t in s.tasks.list() if t.id == queued.id][0])["state"]
    assert state == "active", f"a task that is running was shown to the client as {state!r}"
