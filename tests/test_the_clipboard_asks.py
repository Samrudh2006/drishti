"""Reading and replacing the clipboard asks, because the clipboard is the person's.

Measured on the tree before this change, through the loop: `clipboard read` asked nobody
and `clipboard write "text"` asked nobody. Reading puts whatever the person last copied -
passwords, private messages, a code - into the run and on to whichever model answers it,
and a hosted model cannot give it back. Writing replaces what they had copied, so the next
paste is not their text.

The paste chord was already gated (`press ctrl+V` asks, through `provenance_verdict`'s
clipboard origin). The gap was that the verb form never reached that check: the origin is
set from the chord, and a `clipboard read` line has no chord.
"""

from __future__ import annotations

import asyncio
from typing import Any

from drishti.engine.commands import parse_line
from drishti.engine.safety import SafetyGate
from drishti.engine.types import Frame

JPEG = b"\xff\xd8\xff\xd9"


def asks(line: str) -> int:
    """How many times this line asks a person, as the parser reads it."""
    gate = SafetyGate(decider=None, live=True)
    asked: list[str] = []

    async def hook(cmd: Any, verdict: Any) -> bool:
        asked.append(cmd.raw)
        gate.confirm_how = "terminal"
        return True

    gate.confirm = hook
    cmd = parse_line(line)
    assert cmd is not None, line
    asyncio.run(gate.check(cmd, Frame(jpeg=JPEG, width=320, height=200, t=0.0), targets=[]))
    return len(asked)


def test_reading_the_clipboard_asks_once() -> None:
    """Mutation: remove the `read` branch from `provenance_verdict` and this reads 0."""
    assert asks("clipboard read") == 1


def test_replacing_the_clipboard_asks_once() -> None:
    """Mutation: remove the `write` branch and this reads 0."""
    assert asks('clipboard write "hello"') == 1


def test_the_paste_chord_still_asks() -> None:
    """The path that already worked, held so a change to the new branches cannot break it."""
    assert asks("press ctrl+v") == 1


def test_a_line_that_touches_nothing_asks_nobody() -> None:
    """Mutation: ask for every line and this reads 1."""
    assert asks('say "hello"') == 0
