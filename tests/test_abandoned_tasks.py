"""A task nobody is going to run must not hold the slot.

The served session's task store is one file for the whole process, and it outlives the
session that wrote it. That is what makes the person's queue survive a reconnect - his
work stays his work - and it is also how a stall gets in: a task queued by a session
that is gone stayed "queued" for ever. It never ran, and while it sat in front of the
queue, every task behind it waited too. Nothing errored; the app just stopped working,
which is the worst shape a failure can take.

The rule is both halves. The task stays in the list, because it is the person's work and
hiding it would lose it. It is marked abandoned, so the list says what happened to it,
and it stops holding the slot, so the next task runs.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from drishti.config import Config
from drishti.engine.tasks import ABANDONED, ACTIVE, QUEUED, TaskStore
from drishti.server.session import Session


class Ws:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, message: str) -> None:
        self.sent.append(json.loads(message))


def test_a_task_queued_by_a_session_that_is_gone_is_abandoned_and_frees_the_slot(tmp_path: Path) -> None:
    path = tmp_path / "tasks.json"

    # A session that queued a second task and then went away without running it.
    dead = TaskStore(str(path), session="s_dead")
    dead.register("s_dead")
    first = dead.add("turn the switch on", activate=True, owner="s_dead")
    queued = dead.add("open the calculator", owner="s_dead")
    assert dead.get(queued.id).status == QUEUED
    dead.forget("s_dead")

    # The next process opens the same file. Its session is the only one alive.
    live = TaskStore(str(path), session="s_live")
    live.register("s_live")
    # Reading the queue alone does not run anything, and it must not lose the task:
    # the person's work is still listed, whatever happened to the session that made it.
    assert [task.id for task in live.list()] == [first.id, queued.id]

    mine = live.add("open the calculator", activate=True, owner="s_live")
    assert mine.status == ACTIVE, "a task behind an abandoned one never took the slot"
    assert live.active() is not None and live.active().id == mine.id
    left = live.get(queued.id)
    assert left is not None and left.status == ABANDONED, left.status if left else "the task vanished"


def test_a_task_from_a_session_that_is_still_here_keeps_its_place(tmp_path: Path) -> None:
    """The rule is about dead sessions, not about queued work in general."""
    store = TaskStore(str(tmp_path / "tasks.json"), session="s_one")
    store.register("s_one")
    store.add("turn the switch on", activate=True, owner="s_one")
    waiting = store.add("then open the calculator", owner="s_one")
    store.add("and type the numbers", activate=True, owner="s_one")
    assert store.get(waiting.id) is not None
    assert store.get(waiting.id).status == QUEUED, "a live session's queued task was abandoned"


def test_the_abandoned_task_says_so_in_its_history(tmp_path: Path) -> None:
    store = TaskStore(str(tmp_path / "tasks.json"), session="s_one")
    store.register("s_one")
    store.add("turn the switch on", activate=True, owner="s_one")
    left = store.add("open the calculator", owner="s_one")
    store.forget("s_one")
    assert any(kind == "task_abandoned" and task_id == left.id for kind, _text, task_id in store.history)


def test_a_task_from_a_file_with_no_owner_is_abandoned_too(tmp_path: Path) -> None:
    """A queue written before owners existed came from a process that is not here."""
    path = tmp_path / "tasks.json"
    path.write_text(
        json.dumps(
            {
                "session": "",
                "tasks": [
                    {"id": 1, "title": "turn the switch on", "status": "active"},
                    {"id": 2, "title": "open the calculator", "status": "queued"},
                ],
                "notes": [],
                "next_note_id": 1,
                "history": [],
            }
        ),
        encoding="utf-8",
    )
    store = TaskStore(str(path), session="s_live")
    store.register("s_live")
    mine = store.add("open the calculator", activate=True, owner="s_live")
    assert mine.status == ACTIVE
    assert store.get(1).status == ABANDONED
    assert store.get(2).status == ABANDONED


def test_a_new_session_starts_the_task_that_a_dead_sessions_task_was_blocking(tmp_path: Path) -> None:
    """The session-level shape of the rule: the second session's task runs."""
    cfg = Config()
    cfg.data_dir = str(tmp_path / "data")
    cfg.runs_dir = str(tmp_path / "runs")
    (tmp_path / "data").mkdir()
    (tmp_path / "runs").mkdir()

    first = Session(cfg, ws=Ws())
    first.add_task("turn the switch on", activate=True)
    waiting = first.add_task("open the calculator")
    asyncio.run(first.close())

    second = Session(cfg, ws=Ws())
    mine = second.add_task("open the calculator", activate=True)
    assert mine.status == "active", "the new session's task never took the slot"
    held = second.tasks.get(waiting.id)
    assert held is not None and held.status == ABANDONED, held.status if held else "the task vanished"
