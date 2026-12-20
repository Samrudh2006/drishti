"""A drag ends where the gate cannot see, so it asks before the drop.

`drag x y x2 y2` moves the pointer across the screen and lets go. A click on a control the
client reported is a known place; a drop is a point, and what is under a point is not
something this gate can read. The same reasoning that makes a blind click a question makes
a drag one, and a drag carries more: a file into a folder, a slider to a value, a selection
onto a delete button.
"""

from __future__ import annotations

import asyncio
from typing import Any

from drishti.engine.commands import Command, parse_line
from drishti.engine.safety import SafetyGate
from drishti.engine.types import Frame

JPEG = b"\xff\xd8\xff\xd9"


def asked_for(line: str) -> list[str]:
    gate = SafetyGate(decider=None, live=True)
    said: list[str] = []

    async def hook(cmd: Any, verdict: Any) -> bool:
        said.append(verdict.reason)
        gate.confirm_how = "terminal"
        return True

    gate.confirm = hook
    cmd = parse_line(line)
    assert isinstance(cmd, Command), line
    asyncio.run(gate.check(cmd, Frame(jpeg=JPEG, width=320, height=200, t=0.0), targets=[]))
    return said


def test_a_drag_asks_once() -> None:
    """Mutation: remove the `drag` branch and this reads 0."""
    assert len(asked_for("drag 10 20 30 40")) == 1


def test_the_question_says_the_drop_can_land_anywhere() -> None:
    said = asked_for("drag 10 20 30 40")
    assert said and "drop" in said[0]


def test_a_pointer_move_does_not_ask() -> None:
    """Moving without pressing carries nothing, so it stays quiet."""
    assert asked_for("move 10 20") == []
