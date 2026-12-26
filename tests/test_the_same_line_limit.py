"""One reply that writes the same pointer line nine times has the rest of it refused.

A reply is one model call. The same click eight times inside it is not a retry across
turns: it is a burst that presses one control again and again on a screen that has not
moved. The cross-turn guard sees repeats between turns; this is the one inside a turn.

Keys and typing are exempt on purpose: their effect can be invisible (a keystroke that
scrolls, a character typed into a field), and refusing them would break the ordinary
"type, then correct it" reply.
"""

from __future__ import annotations

from typing import Any

from drishti.engine.decide import parse
from drishti.engine.gate import Frame
from drishti.engine.loop import SAME_LINE_LIMIT, EngineLoop, Outcome


class Frames:
    def __init__(self, frames: list[Frame]) -> None:
        self.frames = frames
        self.index = 0

    def newest(self) -> Frame | None:
        frame = self.frames[min(self.index, len(self.frames) - 1)]
        self.index += 1
        return frame


def moved() -> Frame:
    return Frame(width=1000, height=800, meta={"windows": 3, "changed_rect": [0, 0, 900, 700]})


def decision(line: str) -> Any:
    parsed = parse(line)
    assert parsed is not None, line
    return parsed


def run(lines: list[str], *, controls: dict[str, str] | None = None) -> tuple[Any, list[str]]:
    """One turn whose reply is `lines`, and what reached the executor."""
    executed: list[str] = []
    turns = [[decision(line) for line in lines] + [decision('done "finished"')]]

    def decide(frame: Frame, task: str, said: Any, turn: Any = None) -> list[Any]:
        return turns.pop(0) if turns else [decision('done "finished"')]

    def execute(item: Any) -> Outcome:
        executed.append(item.summary())
        return Outcome(True, verified=True)

    def control_of(item: Any) -> str | None:
        return (controls or {}).get(item.raw)

    engine = EngineLoop(
        capture=Frames([moved()] * 60),
        decide=decide,
        execute=execute,
        control_of=control_of,
        max_steps=40,
        focus_role=lambda: "AXSearchField",
    )
    return engine.run("press the button until it works"), executed


def test_the_ninth_identical_click_in_one_reply_is_refused() -> None:
    lines = ["click 10 20"] * (SAME_LINE_LIMIT + 1)
    result, executed = run(lines)
    assert executed == ["click 10 20"] * SAME_LINE_LIMIT, executed
    assert any("written 8 times in this reply" in said for said in result.said), result.said


def test_the_limit_is_not_reached_by_eight() -> None:
    lines = ["click 10 20"] * SAME_LINE_LIMIT
    _result, executed = run(lines)
    assert executed == ["click 10 20"] * SAME_LINE_LIMIT, executed


def test_a_different_pointer_line_in_the_same_reply_is_its_own_count() -> None:
    lines = ["click 10 20"] * SAME_LINE_LIMIT + ["click 40 60"]
    _result, executed = run(lines)
    assert executed[-1] == "click 40 60", executed


def test_keys_and_typing_are_exempt() -> None:
    """A repeated keystroke or a typed line is never refused by this limit.

    Other guards may still stop a reply (a press that changed nothing is the cross-turn
    guard's subject), so what is asserted here is this rule's own absence: no burst
    refusal, however many times the reply writes the same key or the same text.
    """
    lines = ["press tab"] * (SAME_LINE_LIMIT + 2) + ['type "hello"'] * (SAME_LINE_LIMIT + 2)
    result, _executed = run(lines)
    assert not any("written 8 times in this reply" in said for said in result.said), result.said


def test_the_history_names_the_control_each_line_acted_on() -> None:
    """The next turn is told "press #5 (button "Save")", not only "press #5"."""
    result, _executed = run(["press #5"], controls={"press #5": 'button "Save"'})
    assert result.confirmed == ['press #5 (button "Save")'], result.confirmed


def test_the_history_keeps_the_line_alone_when_nothing_can_name_it() -> None:
    result, _executed = run(["press #5"])
    assert result.confirmed == ["press #5"], result.confirmed
