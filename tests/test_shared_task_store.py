"""The served session's task store is a file, shared by every session in the process.

A session is built per connection and closed when its client goes away, so an in-memory
store took the person's queue and history with it on every disconnect, and two paths in
one process could hold two stores that never saw each other's tasks.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from drishti.config import Config
from drishti.server.session import Session


class Ws:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, message: str) -> None:
        self.sent.append(json.loads(message))


def config(tmp_path: Path) -> Config:
    cfg = Config()
    cfg.data_dir = str(tmp_path / "data")
    cfg.runs_dir = str(tmp_path / "runs")
    (tmp_path / "data").mkdir(exist_ok=True)
    (tmp_path / "runs").mkdir(exist_ok=True)
    return cfg


def test_a_task_survives_the_session_that_added_it(tmp_path: Path) -> None:
    cfg = config(tmp_path)
    first = Session(cfg, ws=Ws())
    first.tasks.add("turn the switch on", activate=True)
    asyncio.run(first.close())

    second = Session(cfg, ws=Ws())
    titles = [t.title for t in second.tasks.list()]
    assert titles == ["turn the switch on"], (
        f"the queue did not survive the session that wrote it: {titles!r} (the store is "
        "in memory, so a disconnect or a restart loses every task)"
    )


def test_two_sessions_in_one_process_share_the_store(tmp_path: Path) -> None:
    cfg = config(tmp_path)
    a = Session(cfg, ws=Ws())
    b = Session(cfg, ws=Ws())
    a.tasks.add("turn the switch on", activate=True)
    assert [t.title for t in b.tasks.list()] == ["turn the switch on"], (
        "two sessions in one process hold two stores: a task added through one is invisible "
        "to the other"
    )


def test_closing_one_session_does_not_close_the_shared_store(tmp_path: Path) -> None:
    """The guard: a shared store must stay usable after a session closes."""
    cfg = config(tmp_path)
    first = Session(cfg, ws=Ws())
    first.tasks.add("turn the switch on", activate=True)
    asyncio.run(first.close())

    second = Session(cfg, ws=Ws())
    second.tasks.add("then open notepad")  # would raise if the shared store were closed
    assert len(second.tasks.list()) == 2
