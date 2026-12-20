"""`copy` replaces the clipboard, so it asks like `clipboard write` does.

`clipboard write "text"` asks. `copy x y w h` puts a region of the screen on the
clipboard, replacing whatever the person had there, and asked nobody. It is the same
harm by a different verb - their next paste is not their text - so it is the same
question.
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


def test_copy_asks_once() -> None:
    """Mutation: remove the `copy` branch and this reads 0."""
    assert len(asked_for("copy 10 10 100 100")) == 1


def test_the_question_says_the_clipboard_is_replaced() -> None:
    said = asked_for("copy 10 10 100 100")
    assert said and "clipboard" in said[0]
    assert "replac" in said[0]


def test_the_two_clipboard_writes_ask_alike() -> None:
    """One verb that writes the clipboard asks, so the other one has to as well."""
    assert len(asked_for('clipboard write "hi"')) == 1
    assert len(asked_for("copy 10 10 100 100")) == 1
