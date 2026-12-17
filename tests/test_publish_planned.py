"""What makes a task worth sending again.

The client is sent a task once and then only when its version changes, and the
version has to name every field the state is built from. `planned` was missing: a
task that became planned while its status stayed the same was treated as already
published and never sent, so the client kept showing the state before it.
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


def session(tmp_path: Path) -> tuple[Session, Ws]:
    cfg = Config()
    cfg.data_dir = str(tmp_path / "data")
    cfg.runs_dir = str(tmp_path / "runs")
    (tmp_path / "data").mkdir()
    (tmp_path / "runs").mkdir()
    ws = Ws()
    return Session(cfg, ws=ws), ws


def states(ws: Ws) -> list[Any]:
    return [event["data"]["state"] for event in ws.sent if event["type"] == "task.updated"]


def test_a_task_that_becomes_planned_is_sent_again(tmp_path: Path) -> None:
    s, ws = session(tmp_path)
    task = s.tasks.add("plan the trip", activate=True)
    asyncio.run(s.publish_tasks())
    assert states(ws) == ["active"], states(ws)

    # The planner lane's planned ending: the state changes, the status does not, and
    # no note is written in this test - which is exactly the case the version key has
    # to cover on its own.
    s.planned.add(task.id)
    asyncio.run(s.publish_tasks())
    assert states(ws)[-1] == "planned", (
        "the state changed and the client was never told: the version key leaves out a field the "
        f"state is built from (sent {states(ws)})"
    )


def test_an_unchanged_task_is_still_sent_only_once(tmp_path: Path) -> None:
    """The other half: adding the field must not turn the publisher into a flood."""
    s, ws = session(tmp_path)
    s.tasks.add("plan the trip", activate=True)
    asyncio.run(s.publish_tasks())
    asyncio.run(s.publish_tasks())
    asyncio.run(s.publish_tasks())
    assert states(ws) == ["active"], states(ws)
