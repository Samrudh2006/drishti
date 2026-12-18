"""A `point "..."` line: the name route first, the pointer second, the check on its pixel.

These drive the real `_point` with a stub pointer and a stubbed dispatch, so what is
under test is the order and the refusal, not the pointer lane's own wire.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from drishti.clock import ActionTiming
from drishti.elements import ElementTable
from drishti.brain.loop import Brain
from drishti.engine.commands import Command
from drishti.engine.types import Frame

FRAME = Frame(jpeg=b"", width=1280, height=720, t=0.0)
SEARCH = {"role": "button", "title": "Search", "x": 200, "y": 10, "w": 80, "h": 24}
SAVE = {"role": "button", "title": "Save", "x": 300, "y": 10, "w": 60, "h": 24}


class StubPointer:
    """A pointer lane that returns fixed lines through the dispatch it is given."""

    name = "stub-pointer"

    def __init__(self, lines: list[str]) -> None:
        self.lines = lines
        self.calls: list[str] = []
        self.sent: list[tuple[str, bool]] = []

    async def point(self, instruction: str, **kw: Any) -> Any:
        self.calls.append(instruction)
        dispatch = kw["dispatch"]
        for line in self.lines:
            self.sent.append((line, await dispatch(line)))
        return SimpleNamespace(
            status="done",
            detail="",
            steps=len(self.lines),
            step_ms=[],
            inference_ms=[],
            setup_ms=0.0,
            first_press_ms=None,
            lines=self.lines,
            summary=lambda: "pointer done",
        )


def brain(
    rows: dict[int, dict[str, Any]],
    pointer: StubPointer | None,
    *,
    fail: str = "",
    deny: bool = False,
) -> tuple[Any, list[tuple[str, str]]]:
    """The real `_point`, on a Brain with only the pieces it touches, and what it sent."""
    b = object.__new__(Brain)  # the method under test, none of the loop around it
    b.print = lambda *a, **k: None
    b.telemetry = None
    b.cfg = SimpleNamespace(dry_run=False)
    b.ring = SimpleNamespace(newest=lambda: FRAME)
    b.clock = SimpleNamespace(now=lambda: 1.0)
    b.killswitch = SimpleNamespace(stopped=False)
    b.interrupted = asyncio.Event()
    b.timings = []
    b.confirmed = []
    b.feedback = []
    b.table = ElementTable(table="t", frame_seq=1, width=1280, height=720, elements=rows)
    b.pointer = pointer
    b.stops_on_refused_line = False
    sent: list[tuple[str, str]] = []

    async def dispatch(sub: Command, t: ActionTiming, frame: Frame) -> None:
        # The real `_dispatch` finishes its timing; `_point` reads the last one back to
        # decide whether the line ran, so the stub has to leave it where it looks.
        sent.append((sub.raw, sub.verb))
        b.timings.append(t)
        if deny:
            t.extra["verdict"] = "deny"
        elif fail and sub.verb == fail:
            t.extra["error"] = "stale_target"

    b._dispatch = dispatch
    return b, sent


def run(b: Any, instruction: str) -> ActionTiming:
    timing = ActionTiming(turn=1, index=0, command=f'point "{instruction}"')
    cmd = Command("point", {"text": instruction}, f'point "{instruction}"', 0)
    asyncio.run(b._point(cmd, timing, FRAME))
    return timing


def test_a_named_control_is_pressed_by_id_and_the_pointer_is_not_asked() -> None:
    pointer = StubPointer([])
    b, sent = brain({1: SEARCH}, pointer)
    timing = run(b, "Click the Search button")
    assert pointer.calls == [], "the pointer lane is not asked for a control we can name"
    assert sent == [("press #1", "el_press")]
    assert timing.extra["aim_route"] == "name"


def test_an_instruction_that_names_nothing_goes_to_the_pointer() -> None:
    pointer = StubPointer([])
    b, sent = brain({1: SEARCH}, pointer)
    timing = run(b, "click that little icon in the corner")
    assert pointer.calls == ["click that little icon in the corner"]
    assert sent == []
    assert timing.extra["aim_route"] == "pointer"


def test_a_pointer_click_on_the_control_the_instruction_names_is_sent() -> None:
    """The name route did not land (a stale table), so the pointer is asked; its
    point is on the named control, so it goes out."""
    pointer = StubPointer(["click 220 20"])
    b, sent = brain({1: SEARCH, 2: SAVE}, pointer, fail="el_press")
    timing = run(b, "Click the Search button")
    assert ("press #1", "el_press") in sent, "the name route was tried first"
    assert pointer.sent == [("click 220 20", True)], "the click on the named control was sent"
    assert timing.extra["aim_route"] == "name_failed"


def test_a_pointer_click_on_a_different_control_is_refused_and_named() -> None:
    pointer = StubPointer(["click 320 20"])
    b, sent = brain({1: SEARCH, 2: SAVE}, pointer, fail="el_press")
    timing = run(b, "Click the Search button")
    assert pointer.sent == [("click 320 20", False)], "the click on Save was not sent"
    assert "Save" in " ".join(b.feedback), "the model is told what the pointer actually aimed at"
    assert "Search" in " ".join(b.feedback), "and what the instruction asked for"
    assert timing.extra["aim_verdict"] == "wrong_target"


def test_a_refused_name_route_is_not_asked_again_through_the_pointer() -> None:
    """The gate said no: asking the pointer would be asking a second way for an
    answer that was already given."""
    pointer = StubPointer(["click 220 20"])
    b, sent = brain({1: SEARCH}, pointer, deny=True)
    run(b, "Click the Search button")
    assert sent == [("press #1", "el_press")]
    assert pointer.calls == []
