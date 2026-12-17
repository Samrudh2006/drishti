"""A task the person cancelled is recorded as stopped, everywhere, or nowhere.

`Session.stop()` added the task to `self.stopped` - so the client was told "stopped" -
and then called `tasks.done()`, which wrote the task into the store as DONE and put
`task_done` in the history. Two records of one task disagreeing about whether anything
finished, and the one a person or a support log reads saying it completed.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from drishti.config import Config
from drishti.engine.tasks import TaskStore
from drishti.server.session import Session

# The value the store must record for a cancelled task, spelled out rather than
# imported, so this file fails on a base that does not have it yet as an assertion
# instead of as an import error.
STOPPED = "stopped"


class Ws:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, message: str) -> None:
        self.sent.append(json.loads(message))


def session(tmp_path: Path) -> tuple[Session, Ws]:
    cfg = Config()
    cfg.data_dir = str(tmp_path / "data")
    cfg.runs_dir = str(tmp_path / "runs")
    (tmp_path / "data").mkdir()
    (tmp_path / "runs").mkdir()
    ws = Ws()
    return Session(cfg, ws=ws), ws


def test_a_stopped_task_is_stopped_in_the_store_the_history_and_the_summary(tmp_path: Path) -> None:
    s, ws = session(tmp_path)
    task = s.tasks.add("turn the switch on", activate=True)
    s.current = task.id

    asyncio.run(s.stop(notify=True))

    stored = [t for t in s.tasks.list() if t.id == task.id][0]
    assert stored.status == STOPPED, f"a cancelled task was recorded as {stored.status!r}"
    kinds = [kind for kind, _text, task_id in s.tasks.history if task_id == task.id]
    assert "task_done" not in kinds, f"the history claims a completion for a cancelled task: {kinds}"
    assert "task_stopped" in kinds, kinds
    assert "turn the switch on" not in s.tasks.summary(), (
        f"a cancelled task came back to the model as work to do: {s.tasks.summary()!r}"
    )
    assert [e["data"]["state"] for e in ws.sent if e["type"] == "task.updated"][-1] == "stopped"


def test_the_store_records_a_stop_without_calling_it_done() -> None:
    """The store's own contract, without a session around it."""
    store = TaskStore()
    task = store.add("buy milk", activate=True)
    store.stop(task.id)
    assert store.list()[0].status == STOPPED
    assert [kind for kind, _t, _i in store.history] == ["task_add", "task_stopped"]
    assert store.summary() == "none"


def test_a_done_task_is_still_done_and_still_leaves_the_summary() -> None:
    """The guard: the ordinary ending is unchanged."""
    store = TaskStore()
    task = store.add("buy milk", activate=True)
    store.done(task.id)
    assert store.list()[0].status == "done"
    assert [kind for kind, _t, _i in store.history] == ["task_add", "task_done"]
    assert store.summary() == "none"
