"""A task a person starts must ask for the element table.

The promise the page makes is that Drishti clicks a control by its name rather than
guessing a pixel. That needs the accessibility table, and `refresh_elements()` had
exactly one caller: the `call()` RPC path (observe, run_task, act, decide). A task a
person starts does not go through `call()` - it goes through `plan()` - so on the path
a person actually takes the reader was never asked at all, and the client-exe check
reported `elements: 0` because nothing had looked.

This is a unit test of the wiring: the reader itself is exercised on a real Windows
machine by the client-exe workflow. What it pins is that the task path asks, once,
before the plan is formed.
"""

from __future__ import annotations

import asyncio
from typing import Any

from drishti.server.session import Session


class Task:
    def __init__(self) -> None:
        self.id = 1
        self.title = "open Notepad"
        self.status = "active"


class Planned(Session):
    """A session that runs `plan()` with everything but the wiring faked."""

    def __init__(self) -> None:
        self.cfg = type("Cfg", (), {"max_seconds": 5, "guide": False})()
        self.tasks = type("Store", (), {"note": lambda *a: None, "done": lambda *a: None})()
        self.guide_history: list[Any] = []
        self.refreshed = 0
        self.planned_after = None

    async def publish_tasks(self, *_a: Any, **_k: Any) -> None:
        return None

    async def label(self, _value: Any) -> None:
        return None

    async def fresh(self) -> None:
        return None

    def refresh_elements(self) -> None:
        # The real one reads the Windows tree. Here it only records that it was asked,
        # and in what order relative to the plan being formed.
        self.refreshed += 1

    async def _preview_then_run(self, _b: Any, _t: Any) -> Any:
        self.planned_after = self.refreshed
        raise RuntimeError("stop here: the plan itself is not what this test is about")


def run_plan() -> Planned:
    session = Planned()
    try:
        asyncio.run(session.plan(object(), Task()))
    except Exception:
        # `plan()` goes on to publish a result, a store and a label. None of that is
        # this test's subject: the assertion is about what happened before the plan.
        pass
    return session


def test_the_task_path_asks_for_the_element_table_before_it_plans() -> None:
    session = run_plan()
    assert session.refreshed == 1, (
        "the task path never asked for the element table, so a task a person starts "
        "plans without a single named control"
    )
    assert session.planned_after == 1, "the reader was asked after the plan was formed, not before"
