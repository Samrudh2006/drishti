"""A plan preview gates the task that owns the plan, and no other task's lines.

Tested on the sink itself with two task ids and one pending plan: the rule, not
the session's job queue.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from drishti.engine.sink import ClientSink


def sink(line_task: Any, plan_task: int = 2) -> tuple[ClientSink, Any]:
    clock = SimpleNamespace(now=lambda: 0.0)
    session = SimpleNamespace(
        clock=clock,
        pending_plan=(plan_task, ['type "x"']),
        plan_refusals=[],
        line_task=line_task,
        scripted_ok=lambda mode: True,
        mode="background",
        local=False,
    )
    return ClientSink(session), session


def cmd(verb: str = "type", raw: str = 'type "x"') -> Any:
    return SimpleNamespace(verb=verb, raw=raw, args={})


def test_the_pending_tasks_own_line_is_refused_and_recorded() -> None:
    s, session = sink(line_task=2)
    out = asyncio.run(s.execute(cmd(), None))
    assert out.error and out.error.startswith("plan_not_approved")
    assert session.plan_refusals == [{"line": 'type "x"', "task": 2}]


def test_a_line_nobody_has_tagged_is_refused_too() -> None:
    s, session = sink(line_task=None)
    out = asyncio.run(s.execute(cmd(), None))
    assert out.error and out.error.startswith("plan_not_approved")


def test_another_tasks_line_is_not_refused_for_this_plan() -> None:
    s, session = sink(line_task=1)
    try:
        out = asyncio.run(s.execute(cmd(), None))
        error = out.error or ""
    except Exception as exc:  # it got past the plan gate and failed later, on the fake session
        error = f"past the gate: {type(exc).__name__}"
    assert not error.startswith("plan_not_approved")
    assert session.plan_refusals == []
