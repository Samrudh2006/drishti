"""Repeating a remembered run on a live session: the lines, or the refusal.

`SessionOurBrain.repeat` is the one place a person's "do that again" turns back into
lines. What it must never do is run half a record and improvise the rest, so both halves
are pinned here: every control is resolved against the screen before anything is posted,
and a control that is gone stops the whole thing with a sentence.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from drishti import workmemory as wm
from drishti.engine.session import SessionOurBrain


class Elements:
    """The element store, answering with whatever table the test hands it."""

    def __init__(self, rows: dict[int, dict[str, Any]]) -> None:
        self.table = SimpleNamespace(elements=rows)
        self.asked = 0

    async def wait_for(self, seq: Any, width: Any, height: Any) -> Any:
        self.asked += 1
        return self.table


class Ring:
    def __init__(self) -> None:
        self.frame = SimpleNamespace(seq=1, width=320, height=200, meta={"app": "Notepad"})

    def newest(self) -> Any:
        return self.frame


class Sink:
    """A sink with a session on it, so `_say_line` has somewhere to go."""

    def __init__(self) -> None:
        self.said: list[str] = []
        self.s = SimpleNamespace(emit=self._emit)
        self.stopping = lambda: False

    async def _emit(self, kind: str, **data: Any) -> None:
        if kind == "say":
            self.said.append(str(data.get("text", "")))


def brain(rows: dict[int, dict[str, Any]], *, front: str = "Notepad") -> SessionOurBrain:
    built = SessionOurBrain(
        provider=None,
        decider=None,
        ring=Ring(),
        executor=Sink(),
        gate=None,
        clock=None,
        elements=Elements(rows),
    )
    built._front_app = lambda: front  # type: ignore[method-assign]
    return built


def a_run(**kwargs: Any) -> wm.Run:
    base: dict[str, Any] = {
        "asked": "save the note in notepad",
        "app": "Notepad",
        "result": wm.DONE,
        "steps": [
            {"action": "open", "target": "notepad"},
            {"action": "press_control", "role": "AXButton", "label": "Save"},
        ],
        "at": 1000.0,
    }
    base.update(kwargs)
    return wm.note_run(**base)


def test_a_record_that_fits_the_screen_is_posted_line_by_line() -> None:
    built = brain({1: {"role": "AXButton", "title": "Save", "x": 0, "y": 0, "w": 10, "h": 10}})
    posted: list[list[str]] = []

    async def fake_raw(lines: Any) -> Any:
        posted.append(list(lines))
        built.timings = []
        return []

    built.raw = fake_raw  # type: ignore[method-assign]

    async def go() -> Any:
        plan = await built.plan_repeat(a_run())
        assert plan.ready
        return await built.run_lines(a_run(), plan.lines)

    result = asyncio.run(go())
    assert result.status == "done"
    assert posted == [['open "notepad"', "click #1"]]


def test_a_control_that_is_gone_posts_nothing_and_says_which_step() -> None:
    built = brain({1: {"role": "AXButton", "title": "Cancel", "x": 0, "y": 0, "w": 10, "h": 10}})
    posted: list[list[str]] = []

    async def fake_raw(lines: Any) -> Any:
        posted.append(list(lines))
        return []

    built.raw = fake_raw  # type: ignore[method-assign]
    plan = asyncio.run(built.plan_repeat(a_run()))
    assert not plan.ok
    assert plan.refused_at == 2
    assert "Save" in plan.reason
    assert posted == []


def test_a_run_that_typed_asks_for_the_words_and_then_posts_them() -> None:
    built = brain({1: {"role": "AXTextField", "title": "Search", "x": 0, "y": 0, "w": 10, "h": 10}})
    posted: list[list[str]] = []

    async def fake_raw(lines: Any) -> Any:
        posted.append(list(lines))
        built.timings = []
        return []

    built.raw = fake_raw  # type: ignore[method-assign]
    run = a_run(steps=[{"action": "type_control", "role": "AXTextField", "label": "Search", "chars": 3}])
    plan = asyncio.run(built.plan_repeat(run))
    assert plan.ok and not plan.ready
    assert "what should it say" in plan.gaps[0].prompt()
    assert posted == [], "nothing is posted before the words are given"

    result = asyncio.run(built.run_lines(run, plan.fill({1: "receipts"})))
    assert result.status == "done"
    assert posted == [['type #1 "receipts"']]


def test_the_wrong_app_in_front_is_refused() -> None:
    built = brain({1: {"role": "AXButton", "title": "Save", "x": 0, "y": 0, "w": 10, "h": 10}}, front="Excel")
    plan = asyncio.run(built.plan_repeat(a_run(steps=[{"action": "press_control", "role": "AXButton", "label": "Save"}])))
    assert not plan.ok
    assert "Excel" in plan.reason and "Notepad" in plan.reason


def test_an_answer_that_is_a_new_instruction_is_not_eaten_by_the_question() -> None:
    from drishti.server.session import Session

    assert not Session._looks_like_a_command(None, "buy milk for the note")  # type: ignore[arg-type]
    assert Session._looks_like_a_command(None, "open chrome")  # type: ignore[arg-type]
    assert Session._looks_like_a_command(None, "Press enter")  # type: ignore[arg-type]
    assert not Session._looks_like_a_command(None, "")  # type: ignore[arg-type]
