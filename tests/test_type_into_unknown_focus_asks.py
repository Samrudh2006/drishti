"""Typed text with nothing published about the focus asks before it lands.

The gate asks when a key press or a typed space would press whatever has focus, and it
asks when the client reports a focused control it cannot verify as a writable field. What
it did not ask about was the plain case: `type "hello"` with no control named, nothing
reported about the focus, and no space or line break in the text. That text lands in
whatever has the caret - a search box, a chat box, a password field - and the run finds
out afterwards. Typing into an unknown field is the same question as pressing Return in
one, so it asks the same way.
"""

from __future__ import annotations

import asyncio
from typing import Any

from drishti.engine.commands import Command, parse_line
from drishti.engine.safety import SafetyGate
from drishti.engine.types import Frame

JPEG = b"\xff\xd8\xff\xd9"
FIELD = {"role": "AXTextField", "title": "Search", "enabled": True, "frame": [10, 10, 200, 30]}


def gate() -> tuple[SafetyGate, list[str]]:
    built = SafetyGate(decider=None, live=True)
    asked: list[str] = []

    async def hook(cmd: Any, verdict: Any) -> bool:
        asked.append(verdict.reason)
        built.confirm_how = "terminal"
        return True

    built.confirm = hook
    return built, asked


def check(built: SafetyGate, line: str, targets: tuple[dict[str, Any], ...] = ()) -> None:
    cmd = parse_line(line)
    assert isinstance(cmd, Command), line
    asyncio.run(built.check(cmd, Frame(jpeg=JPEG, width=320, height=200, t=0.0), targets=list(targets)))


def test_text_with_nothing_published_about_the_focus_asks() -> None:
    """Mutation: drop `type` from the floor condition and this reads 0."""
    built, asked = gate()
    check(built, 'type "hello"')
    assert len(asked) == 1
    assert "focus" in asked[0]


def test_text_into_a_reported_field_does_not_ask() -> None:
    """The ordinary case stays quiet: a published text field is a known place."""
    built, asked = gate()
    check(built, 'type "hello"', targets=(FIELD,))
    assert asked == []


def test_the_same_unknown_field_is_asked_about_once() -> None:
    """Two keystrokes into one unknown field are one question, not one per line."""
    built, asked = gate()
    check(built, 'type "hello"')
    check(built, 'type " there"')
    assert len(asked) == 1
