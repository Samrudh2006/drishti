"""A click with no control under the point asks before it lands.

`click 10 20` with nothing reported about what is at that point presses whatever is there.
The gate asks when a Return would press an unknown focus, and it asks when text lands in an
unknown field; a click at coordinates the client never described is the same ignorance with
a mouse. A click on a control the client reported stays quiet: that one is a known place.
"""

from __future__ import annotations

import asyncio
from typing import Any

from drishti.engine.commands import Command, parse_line
from drishti.engine.safety import SafetyGate
from drishti.engine.types import Frame

JPEG = b"\xff\xd8\xff\xd9"
BUTTON = {"n": 3, "role": "AXButton", "title": "Menu", "x": 10, "y": 10, "w": 20, "h": 20}


def asked_for(line: str, targets: tuple[dict[str, Any], ...] = ()) -> list[str]:
    gate = SafetyGate(decider=None, live=True)
    said: list[str] = []

    async def hook(cmd: Any, verdict: Any) -> bool:
        said.append(verdict.reason)
        gate.confirm_how = "terminal"
        return True

    gate.confirm = hook
    cmd = parse_line(line)
    assert isinstance(cmd, Command), line
    asyncio.run(gate.check(cmd, Frame(jpeg=JPEG, width=320, height=200, t=0.0), targets=list(targets)))
    return said


def test_a_click_with_nothing_under_it_asks() -> None:
    """Mutation: drop `click` from the floor and this reads 0."""
    said = asked_for("click 10 20")
    assert len(said) == 1
    assert "under" in said[0]


def test_a_click_on_a_reported_control_stays_quiet() -> None:
    assert asked_for("click 10 20", targets=(BUTTON,)) == []


def test_a_double_click_blind_asks_too() -> None:
    assert len(asked_for("double 10 20")) == 1
