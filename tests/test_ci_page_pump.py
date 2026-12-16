"""The page pump answers a plan and then lets the task run it.

The frame that failed said a task was "stopped, waiting for a go" while the go had
been sent: the pump's stop condition counts a stopped task as settled, so breaking
on the same pass that answered the plan ended the run with the plan never run and
the pill claiming a step it never took.
"""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]


def load() -> ModuleType:
    path = ROOT / "scripts" / "ci" / "windows_page_shots.py"
    spec = importlib.util.spec_from_file_location("windows_page_shots_pump", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Harness:
    """A session that shows one plan, waits, and only runs it once approved."""

    def __init__(self) -> None:
        self.approved = 0
        self.pumps = 0
        self.result = SimpleNamespace(plans=[], tasks=[])

    async def pump(self, *, seconds: float = 0.25, stop_when: object = None) -> None:
        self.pumps += 1
        if self.pumps == 1:
            self.result.plans.append(["type \"release notes, first draft\"", 'done "typed it"'])
            self.result.tasks.append(SimpleNamespace(state="stopped"))

    async def approve_plan(self, *, approved: bool = True) -> None:
        self.approved += 1
        self.result.tasks[-1].state = "done"


def settled(result: SimpleNamespace) -> bool:
    return bool(result.tasks) and all(task.state in ("done", "stopped", "failed") for task in result.tasks)


def test_the_pump_does_not_stop_on_a_task_it_just_approved() -> None:
    module = load()
    harness = Harness()
    asyncio.run(module.pump_with_go(harness, 5.0, settled))
    assert harness.approved == 1, "the go was never sent"
    assert harness.result.tasks[0].state == "done", "the task stopped instead of running its plan"


def test_the_pump_still_stops_when_nothing_is_waiting() -> None:
    module = load()
    harness = Harness()
    harness.pumps = 10  # no plan ever arrives
    harness.result.tasks.append(SimpleNamespace(state="done"))
    asyncio.run(module.pump_with_go(harness, 5.0, settled))
    assert harness.approved == 0


def test_a_plans_closing_done_step_is_the_frames_own_tick() -> None:
    """The task's own plan ends with a `done` step, which is never sent as a line.

    A finished task ticks it, so the check has to read the frame's own plans or it
    calls that tick another task's.
    """
    module = load()

    class Feed:
        def ticked(self) -> list[str]:
            return ['open "Notepad"', 'type "release notes, first draft"', 'done "typed the first line"']

    result = {
        "lines": ['open "Notepad"', 'type "release notes, first draft"'],
        "plans": [['type "release notes, first draft"', 'done "typed the first line"']],
    }
    assert module.ticks_from_another_task(result, Feed()) == []


def test_a_tick_from_the_frame_before_is_still_caught() -> None:
    module = load()

    class Feed:
        def ticked(self) -> list[str]:
            return ['done "opened the page in Chrome"']

    result = {"lines": ['open "Notepad"'], "plans": [['open "Notepad"', 'done "opened it"']]}
    assert module.ticks_from_another_task(result, Feed()) == ['done "opened the page in Chrome"']
