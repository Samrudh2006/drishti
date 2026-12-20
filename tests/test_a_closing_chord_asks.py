"""A chord that closes the window asks, and the question is about the closing.

`press ctrl+w` and `press alt+f4` closed whatever was in front of them and asked nobody.
The keys are not the reason: `ctrl+w` closes a tab in a browser and a window in other apps,
and `alt+f4` closes a window, and in both cases unsaved work is inside whatever goes. So the
sentence says what happens to the work, not which chord did it - naming the chord back to
the person is the spelling again, and the spelling is what we stopped trusting.

The gate sees the chord and not the window's contents, so it cannot say which document is
about to close. It says "what you are working in" and means it.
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


def test_ctrl_w_asks() -> None:
    """Mutation: drop CLOSE_COMBOS from `_combo` and this reads 0."""
    assert len(asked_for("press ctrl+w")) == 1


def test_alt_f4_asks() -> None:
    assert len(asked_for("press alt+f4")) == 1


def test_the_question_is_about_the_work_not_the_chord() -> None:
    said = asked_for("press ctrl+w")
    assert said and "closes" in said[0] and "unsaved" in said[0]
    assert "ctrl" not in said[0].lower() and "f4" not in said[0].lower()


def test_a_chord_that_opens_something_does_not_ask() -> None:
    """`ctrl+t` opens a tab; nothing goes with it."""
    assert asked_for("press ctrl+t") == []
