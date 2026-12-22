"""A press of a named control goes through the control's own action, or says why not.

The failure this file is for, read off run 51011540992: the plan line `press #2` named a
WinForms button, the client posted a mouse message to the window, the sink's own answer
said "sent ... no pointer moved, no focus taken", and the window's counter stayed at zero.
The app never saw a press, and nothing in the sentence said which mechanism had been
tried.

What is held down here:

* A control that publishes InvokePattern is pressed through it, the pointer is never
  taken, and the sentence says the control pressed itself.
* A control that publishes no pattern falls back to the pointer, and the sentence says
  so and gives the reason - a fallback that reads as a press is the same fault in a
  different place.
* Only a press line takes this route: focusing a control is not pressing it.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from drishti.client.dispatch import Dispatcher, _screen_centre
from drishti.elements import parse_table
from drishti.structure import reader as reader_module
from drishti.structure import uia_win


class Recorder:
    """A stand-in desktop that records what it was asked to do."""

    posts_input = True

    def __init__(self) -> None:
        self.ran: list[dict[str, Any]] = []

    def run(self, cmd: dict[str, Any]) -> dict[str, Any]:
        self.ran.append(cmd)
        return {"via": "recorder", "did": f"ran {cmd['line']}", "pointer": "untouched", "window": "probe"}


def run(dispatcher: Dispatcher, line: str, **cmd: Any) -> Any:
    return asyncio.run(dispatcher.run({"cmd_id": "1", "line": line, **cmd}))


BUTTON = {
    "table": "t1",
    "n": 2,
    "role": "button",
    "title": "Count",
    "x": 10,
    "y": 10,
    "w": 20,
    "h": 20,
    "sx": 110,
    "sy": 210,
    "sw": 20,
    "sh": 20,
}


def test_a_control_that_publishes_invoke_is_pressed_through_it(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[tuple[int, int]] = []

    def invoked_at(x: int, y: int) -> tuple[bool, str]:
        asked.append((x, y))
        return True, ""

    monkeypatch.setattr(reader_module, "invoke_at_point", invoked_at)
    actor = Recorder()
    outcome = run(
        Dispatcher(actor=actor, mode="background", supports_elements=True),
        "press #2",
        mode="background",
        element=BUTTON,
    )

    assert outcome.ok
    assert asked == [(120, 220)], "the invoke was not aimed at the centre of the screen box"
    assert actor.ran == [], "the pointer was taken for a control that could press itself"
    assert outcome.observed["route"] == "invoke"


def test_a_control_with_no_pattern_falls_back_and_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        reader_module,
        "invoke_at_point",
        lambda x, y: (False, "the control publishes no invoke pattern"),
    )
    actor = Recorder()
    outcome = run(
        Dispatcher(actor=actor, mode="background", supports_elements=True),
        "press #2",
        mode="background",
        element=BUTTON,
    )

    assert outcome.ok
    assert actor.ran, "the fallback did not run: a press that goes nowhere must still try the pointer"
    assert "no invoke pattern" in outcome.observed["route"]
    from drishti.act.background import honest

    said = honest(outcome.observed)
    assert said.startswith("posted"), said
    assert "no invoke pattern" in said, said
    assert "no pointer moved" in said, said


def test_focusing_a_control_does_not_press_it(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[tuple[int, int]] = []
    monkeypatch.setattr(reader_module, "invoke_at_point", lambda x, y: asked.append((x, y)) or (True, ""))
    actor = Recorder()
    outcome = run(
        Dispatcher(actor=actor, mode="background", supports_elements=True),
        "focus #2",
        mode="background",
        element=BUTTON,
    )

    assert outcome.ok
    assert asked == [], "focusing a control invoked it, which presses it"
    assert actor.ran, "focusing a control did not go through the pointer at all"


def test_the_sentence_for_an_invoke_is_not_the_sentence_for_a_post() -> None:
    from drishti.act.background import honest, short_honest

    assert honest({"route": "invoke", "pointer": "untouched"}).startswith("invoked the control's own action")
    assert short_honest({"route": "invoke"}) == "the control pressed itself"
    assert honest({"pointer": "untouched", "window": "probe"}).startswith("posted to probe")


# ------------------------------------------------------------ the point lookup itself
class FakePattern:
    def __init__(self, fails: bool = False) -> None:
        self.fails = fails
        self.invoked = 0

    def Invoke(self) -> None:
        self.invoked += 1
        if self.fails:
            raise RuntimeError("the control refused")


class FakeControl:
    def __init__(self, pattern: Any = None) -> None:
        self.pattern = pattern

    def GetInvokePattern(self) -> Any:
        if self.pattern is None:
            raise AttributeError("no pattern")
        return self.pattern


class FakeClient:
    def __init__(self, control: Any) -> None:
        self.control = control
        self.points: list[tuple[int, int]] = []

    def ElementFromPoint(self, x: int, y: int) -> Any:
        self.points.append((x, y))
        return self.control


def test_the_point_lookup_invokes_the_control_under_it() -> None:
    pattern = FakePattern()
    client = FakeClient(FakeControl(pattern))
    invoked, why = uia_win.invoke_at_point(120, 220, auto=client)
    assert invoked and why == ""
    assert pattern.invoked == 1
    assert client.points == [(120, 220)]


def test_a_control_with_no_pattern_is_an_answer_not_a_fault() -> None:
    invoked, why = uia_win.invoke_at_point(120, 220, auto=FakeClient(FakeControl(None)))
    assert not invoked
    assert "no invoke pattern" in why


def test_a_client_that_cannot_read_a_point_says_that() -> None:
    invoked, why = uia_win.invoke_at_point(1, 2, auto=object())
    assert not invoked
    assert "cannot read a control at a point" in why


def test_a_desktop_with_no_point_route_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reader_module.sys, "platform", "linux")
    invoked, why = reader_module.invoke_at_point(1, 2)
    assert not invoked
    assert "not wired on this desktop" in why


class ControlFromPointClient:
    """The spelling the `uiautomation` package actually has.

    `UiaReader.auto()` returns that module on Windows, and it names the point lookup
    `ControlFromPoint`, not `ElementFromPoint`. Run 51035529760 asked for the second name,
    got nothing, and fell back to the pointer on every press while saying the client could
    not read a control at a point.
    """

    def __init__(self, control: Any) -> None:
        self.control = control
        self.points: list[tuple[int, int]] = []

    def ControlFromPoint(self, x: int = 0, y: int = 0) -> Any:
        self.points.append((x, y))
        return self.control


def test_the_point_lookup_answers_to_the_name_the_module_has() -> None:
    pattern = FakePattern()
    client = ControlFromPointClient(FakeControl(pattern))
    invoked, why = uia_win.invoke_at_point(120, 220, auto=client)
    assert invoked and why == ""
    assert pattern.invoked == 1
    assert client.points == [(120, 220)]


def test_a_row_keeps_the_screen_box_the_client_measured() -> None:
    table = parse_table(
        {
            "table": "t1",
            "frame_seq": 3,
            "frame": [640, 480],
            "elements": [
                {
                    "n": 2,
                    "role": "button",
                    "x": 128,
                    "y": 128,
                    "w": 22,
                    "h": 22,
                    "sx": 258,
                    "sy": 242,
                    "sw": 22,
                    "sh": 22,
                }
            ],
        }
    )
    row = table.get(2)
    assert row is not None
    # The invoke is aimed at the screen box, not the frame box: the two disagree by the
    # frame's own offset, and the frame box aimed at as screen is a press somewhere else.
    assert _screen_centre(row, 139, 139) == (269, 253)


def test_a_row_without_a_screen_box_aims_where_the_click_would() -> None:
    table = parse_table(
        {
            "table": "t1",
            "frame_seq": 3,
            "frame": [640, 480],
            "elements": [{"n": 2, "role": "button", "x": 128, "y": 128, "w": 22, "h": 22}],
        }
    )
    row = table.get(2)
    assert row is not None
    assert _screen_centre(row, 139, 139) == (139, 139)


def test_the_press_line_names_the_control_it_pressed(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    """The line has to say WHAT was pressed, not only where.

    Run 51039022116 pressed #2 three times and every line carried boxes only: the row was
    a 22x22 box while the control the check had numbered #2 measured 240x64, and nothing
    in the log could say which control the invoke had actually reached.
    """
    monkeypatch.setattr(reader_module, "invoke_at_point", lambda x, y: (True, ""))
    dispatcher = Dispatcher(actor=Recorder(), mode="background", supports_elements=True)
    run(dispatcher, "press #2", mode="background", element=BUTTON)
    out = capsys.readouterr().out
    assert "element press: #2" in out, out
    assert "role='button'" in out, out
    assert "title='Count'" in out, out


def test_the_printed_table_is_numbered_the_way_the_session_numbers_it(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    """A plan line's number must be the session's number, not the reader's.

    The reader walks the tree, so a window and the label inside it come before the button
    beside them; the session moves the roles a person acts on to the front before it
    numbers anything. A check that prints the reader's order and builds `press #2` from it
    presses whatever the session put at #2 - run 51039022116's miss, reported as a press
    that did not reach the control it named.
    """
    from drishti.client import __main__ as client_main
    from drishti.structure import reader as reader_module

    class Row:
        def __init__(self, role: str, title: str) -> None:
            self.role = role
            self.name = title

        def label(self) -> str:
            return self.name

    raw = [Row("window", "probe"), Row("text", "not pressed"), Row("button", "Press me")]
    monkeypatch.setattr(reader_module, "read_elements", lambda: raw)

    assert client_main.click_table() == 0
    printed = [line for line in capsys.readouterr().out.splitlines() if line.startswith("click-table: #")]
    assert printed[0].endswith("role=button title='Press me'"), printed
    assert printed[1].endswith("role=window title='probe'"), printed


def test_a_working_press_is_seen_in_the_row_it_changed() -> None:
    """The press's own change check has to read the row it compares.

    Every row in a session's table is a dict, and `_element_state` read attributes off it:
    "" for every name, True for every flag, so the state before and after a press was the
    same empty tuple. Run 51042146191 invoked the probe's button, the button's title went
    from "Press me" to "pressed 1", the check said "the control looks the same afterwards"
    and the run pressed it again - the window counted two presses for one plan line.
    """
    from drishti.engine.adapter import OurBrain

    def table_with(title: str) -> Any:
        return parse_table(
            {
                "table": "t1",
                "frame_seq": 1,
                "frame": [640, 480],
                "elements": [{"n": 2, "role": "button", "title": title, "x": 10, "y": 10, "w": 20, "h": 20}],
            }
        )

    stub = SimpleNamespace(elements=table_with("Press me"))
    before = OurBrain._element_state(stub, 2)
    stub.elements = table_with("pressed 1")
    after = OurBrain._element_state(stub, 2)

    assert before != ("", "", "", True, "", ()), f"the row was read as nothing: {before}"
    assert "Press me" in before, before
    assert before != after, "a changed title was not seen as a change"
