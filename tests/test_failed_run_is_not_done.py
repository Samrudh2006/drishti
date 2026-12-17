"""A run that failed is recorded as stopped, not as done.

The session told the client "stopped" for a failed, timed-out or crashed run - it adds
the task to `self.stopped` and emits an error - and then wrote `tasks.done()` over it.
The store and the task history therefore recorded a completion for a run that never
finished, which is the same false success the lane avoids one layer up.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from drishti import instant
from drishti.config import Config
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
    (tmp_path / "data").mkdir()
    (tmp_path / "runs").mkdir()
    return Session(cfg, ws=Ws())


def test_a_run_that_crashes_is_stopped_in_the_store_not_done(tmp_path: Path) -> None:
    s = session(tmp_path)
    task = s.tasks.add("open notepad", activate=True)
    s.current = task.id

    # No frame has ever arrived, so the instant lane raises before it can act: the run
    # ends through `task_crashed`, which is the path a real crash takes.
    asyncio.run(s.run_instant(task, instant.Intent(kind="open", text="notepad")))

    stored = [t for t in s.tasks.list() if t.id == task.id][0]
    kinds = [kind for kind, _text, task_id in s.tasks.history if task_id == task.id]
    assert stored.status == STOPPED, (
        f"a run that crashed was recorded as {stored.status!r} with history {kinds}: the store claims "
        "a completion the run never reached"
    )
    assert "task_done" not in kinds, kinds
    assert "task_stopped" in kinds, kinds
    assert s.current is None
