"""The control a line names, and the yes that has to still be about it.

A line written against one read of an app's controls is only safe while the control
it names is still that control. These tests cover the ways it stops being one - it
moved, it was renamed, it was disabled, it is gone, its dialog closed - and the two
answers that must not act: a bare yes to nothing in particular, and a yes whose focus
moved while the person was reading the question.

The last group runs the real sink, because the check is only worth having if the line
it refuses never reaches the client.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from drishti.clock import SessionClock
from drishti.elements import ElementStore, parse_table
from drishti.engine import controlguard
from drishti.engine.commands import Command
from drishti.engine.confirmation import Confirmation
from drishti.engine.sink import ClientSink
from drishti.engine.types import Frame


def element(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"role": "AXButton", "title": "Send", "x": 40, "y": 60, "w": 80, "h": 30}
    base.update(over)
    return base


def table(*elements: dict[str, Any], name: str = "t1", seq: int = 7) -> Any:
    rows = []
    for i, el in enumerate(elements, 1):
        row = {
            "n": el.get("n", i),
            "role": el.get("role", "AXButton"),
            "x": el["x"],
            "y": el["y"],
            "w": el["w"],
            "h": el["h"],
        }
        for key in ("title", "label", "id", "dialog", "ancestor"):
            if key in el:
                row[key] = el[key]
        if el.get("enabled") is False:
            row["enabled"] = False
        rows.append(row)
    return parse_table({"table": name, "frame_seq": seq, "frame": [1000, 800], "elements": rows})


# ------------------------------------------------------------------ the comparison


def test_the_same_control_read_twice_is_the_same_control() -> None:
    before = controlguard.read(element(), 1, app="Notepad", windows=1)
    after = controlguard.read(element(), 1, app="Notepad", windows=1)
    assert controlguard.compare(before, after).ok


def test_a_control_that_moved_is_refused() -> None:
    before = controlguard.read(element(), 1, app="Notepad", windows=1)
    after = controlguard.read(element(x=400), 1, app="Notepad", windows=1)
    verdict = controlguard.compare(before, after)
    assert (verdict.ok, verdict.state) == (False, controlguard.MOVED)
    assert "moved" in verdict.sentence


def test_a_control_that_was_renamed_is_refused() -> None:
    before = controlguard.read(element(), 1, app="Notepad", windows=1)
    after = controlguard.read(element(title="Delete"), 1, app="Notepad", windows=1)
    verdict = controlguard.compare(before, after)
    assert (verdict.ok, verdict.state) == (False, controlguard.RENAMED)
    assert "Delete" in verdict.sentence


def test_a_control_that_changed_role_is_refused() -> None:
    before = controlguard.read(element(), 1, app="Notepad", windows=1)
    after = controlguard.read(element(role="AXTextField"), 1, app="Notepad", windows=1)
    assert controlguard.compare(before, after).state == controlguard.RENAMED


def test_a_control_that_is_greyed_out_now_is_refused() -> None:
    before = controlguard.read(element(), 1, app="Notepad", windows=1)
    after = controlguard.read(element(enabled=False), 1, app="Notepad", windows=1)
    verdict = controlguard.compare(before, after)
    assert (verdict.ok, verdict.state) == (False, controlguard.DISABLED)


def test_a_control_that_is_gone_is_refused() -> None:
    before = controlguard.read(element(), 1, app="Notepad", windows=1)
    verdict = controlguard.compare(before, None)
    assert (verdict.ok, verdict.state) == (False, controlguard.GONE)


def test_a_control_in_a_dialog_that_closed_is_another_window() -> None:
    before = controlguard.read(element(dialog="Save as"), 1, app="Notepad", windows=2)
    after = controlguard.read(element(dialog="Open"), 1, app="Notepad", windows=2)
    verdict = controlguard.compare(before, after)
    assert (verdict.ok, verdict.state) == (False, controlguard.OTHER_WINDOW)


def test_another_app_is_another_window() -> None:
    before = controlguard.read(element(), 1, app="Notepad", windows=1)
    after = controlguard.read(element(), 1, app="Calculator", windows=1)
    assert controlguard.compare(before, after).state == controlguard.OTHER_WINDOW


def test_a_list_that_was_never_read_again_says_so_instead_of_inventing_a_check() -> None:
    before = controlguard.read(element(), 1, app="Notepad", windows=1)
    same = table(element(), name="t1")
    verdict = controlguard.recheck(before, same, table_id="t1", app="Notepad", windows=1)
    assert (verdict.ok, verdict.state) == (True, controlguard.SAME_READ)


def test_a_new_list_is_what_the_comparison_uses() -> None:
    before = controlguard.read(element(), 1, app="Notepad", windows=1)
    fresh = table(element(x=900), name="t2", seq=9)
    verdict = controlguard.recheck(before, fresh, table_id="t1", app="Notepad", windows=1)
    assert (verdict.ok, verdict.state) == (False, controlguard.MOVED)


# ------------------------------------------------------------------- the approval


def test_a_yes_with_no_control_behind_it_does_not_approve_a_control() -> None:
    approval = controlguard.Approval(None, focus="button|Send|")
    verdict = approval.covers(
        controlguard.read(element(), 1, app="Notepad", windows=1), {"role": "button", "title": "Send"}
    )
    assert (verdict.ok, verdict.state) == (False, controlguard.NOT_NAMED)


def test_a_yes_whose_control_is_still_there_approves_it() -> None:
    control = controlguard.read(element(), 1, app="Notepad", windows=1)
    approval = controlguard.Approval(control, focus=controlguard.focus_key({"role": "button", "title": "Send"}))
    verdict = approval.covers(control, {"role": "button", "title": "Send"})
    assert (verdict.ok, verdict.state) == (True, controlguard.UNCHANGED)


def test_focus_that_moved_during_the_approval_refuses_it() -> None:
    """The person was asked about one control and answered after the app moved
    focus somewhere else: the yes belongs to the control they were shown, and that
    is no longer the one a key press would land in."""
    control = controlguard.read(element(), 1, app="Notepad", windows=1)
    approval = controlguard.Approval(control, focus=controlguard.focus_key({"role": "button", "title": "Send"}))
    verdict = approval.covers(control, {"role": "textfield", "title": "Search"})
    assert (verdict.ok, verdict.state) == (False, controlguard.FOCUS_MOVED)
    assert "focus" in verdict.sentence


def test_focus_that_cannot_be_read_is_not_evidence_that_it_did_not_move() -> None:
    control = controlguard.read(element(), 1, app="Notepad", windows=1)
    approval = controlguard.Approval(control, focus=controlguard.focus_key({"role": "button", "title": "Send"}))
    assert approval.covers(control, None).state == controlguard.FOCUS_MOVED


# ------------------------------------------------------- the confirmation that binds


def test_the_confirmation_refuses_a_yes_whose_control_moved() -> None:
    control = controlguard.read(element(), 1, app="Notepad", windows=1)
    question = Confirmation(
        opened_at=10.0, control=control, focus=controlguard.focus_key({"role": "button", "title": "Send"})
    )
    reply = {"approved": True, "typed_at": 11.0, "answered_at": 11.0}
    moved = controlguard.read(element(x=400), 1, app="Notepad", windows=1)
    ok, why = question.answer(reply, after=moved, focus_now={"role": "button", "title": "Send"})
    assert ok is False
    assert "moved" in why


def test_the_confirmation_takes_a_yes_whose_control_is_unchanged() -> None:
    control = controlguard.read(element(), 1, app="Notepad", windows=1)
    question = Confirmation(
        opened_at=10.0, control=control, focus=controlguard.focus_key({"role": "button", "title": "Send"})
    )
    reply = {"approved": True, "typed_at": 11.0, "answered_at": 11.0}
    ok, why = question.answer(reply, after=control, focus_now={"role": "button", "title": "Send"})
    assert (ok, why) == (True, "you confirmed it")


def test_a_question_that_named_no_control_keeps_its_old_meaning() -> None:
    question = Confirmation(opened_at=10.0)
    ok, _ = question.answer({"approved": True, "typed_at": 11.0, "answered_at": 11.0})
    assert ok is True


# ------------------------------------------------------------- the sink, end to end


class Ring:
    def __init__(self, newest: Frame) -> None:
        self.newest_frame = newest

    def newest(self) -> Frame:
        return self.newest_frame


class FakeSession:
    def __init__(self) -> None:
        self.clock = SessionClock()
        self.mode = "background"
        self.local = False
        self.cmd_id = "c_000000000009"
        self.sent_cmd_id: str | None = None
        self.ring = Ring(Frame(jpeg=b"", width=1000, height=800, t=0.0, meta={"display": 0, "windows": 1}))
        self.state: dict[str, Any] = {"frontmost_app": "Notepad"}
        self.target_app = None
        self.elements = ElementStore()
        self.acted: list[tuple[float, str, str]] = []
        self.action_times: list[dict[str, Any]] = []
        self.last_scroll: tuple[float, int, int] | None = None
        self.emitted: list[tuple[str, dict[str, Any]]] = []
        self.requests: list[tuple[str, str, int, dict[str, Any]]] = []
        self.labels: list[str] = []
        self.posted_lines: list[str] = []

    async def emit(self, kind: str, **data: Any) -> None:
        self.emitted.append((kind, data))

    async def request(self, cmd_id: str, kind: str, timeout: int, **payload: Any) -> dict[str, Any] | None:
        self.requests.append((cmd_id, kind, timeout, payload))
        return {"ok": True, "at": 5.0}

    async def label(self, text: str) -> None:
        self.labels.append(text)

    def validate_mode(self, mode: str) -> None:
        pass

    def scripted_ok(self, mode: str) -> bool:
        return False

    async def publish_tasks(self) -> None:
        pass


def line_at_1(session: FakeSession, el: dict[str, Any]) -> Command:
    """The line the model would write for the control it saw at #1."""
    session.elements.put(table(el, name="t_seen"))
    return Command(
        "el_press", {"el": 1, "element": dict(el, role="AXButton", w=80, h=30), "table": "t_seen"}, "press #1"
    )


def test_the_sink_sends_a_control_that_did_not_change() -> None:
    session = FakeSession()
    command = line_at_1(session, element())
    session.elements.put(table(element(), name="t_new", seq=9))
    result = asyncio.run(ClientSink(session).execute(command, session.ring.newest()))
    assert result.error is None
    assert session.requests and session.requests[0][3]["cmds"][0]["element"]["n"] == 1


def test_the_sink_refuses_a_control_that_moved_and_sends_nothing() -> None:
    session = FakeSession()
    command = line_at_1(session, element())
    session.elements.put(table(element(x=500), name="t_new", seq=9))
    result = asyncio.run(ClientSink(session).execute(command, session.ring.newest()))
    assert result.error is not None
    assert result.error.startswith("control_changed (moved)")
    assert session.requests == []


def test_the_sink_refuses_a_control_that_is_gone_and_sends_nothing() -> None:
    session = FakeSession()
    command = line_at_1(session, element())
    session.elements.put(table(element(title="Cancel"), element(title="Send"), name="t_new", seq=9))
    result = asyncio.run(ClientSink(session).execute(command, session.ring.newest()))
    assert result.error is not None and "control_changed" in result.error
    assert session.requests == []


@pytest.mark.parametrize("state", [controlguard.MOVED, controlguard.RENAMED, controlguard.DISABLED, controlguard.GONE])
def test_every_way_a_control_stops_being_itself_refuses_the_line(state: str) -> None:
    session = FakeSession()
    command = line_at_1(session, element())
    if state == controlguard.GONE:
        session.elements.put(table(element(n=2, title="Other"), name="t_new", seq=9))
    elif state == controlguard.DISABLED:
        session.elements.put(table(element(enabled=False), name="t_new", seq=9))
    elif state == controlguard.RENAMED:
        session.elements.put(table(element(title="Delete"), name="t_new", seq=9))
    else:
        session.elements.put(table(element(y=400), name="t_new", seq=9))
    result = asyncio.run(ClientSink(session).execute(command, session.ring.newest()))
    assert result.error is not None and state in result.error


def test_an_unread_screen_refuses_the_line_and_says_so() -> None:
    """A screen nobody read is not a screen without the control on it.

    The session says the read did not happen by handing back an ActionList that carries
    it; the sink turns that into the sentence, with the line that did not run named. The
    one thing the sentence must never say is that a control was not found, because that
    is a claim about a screen we never saw.
    """
    from drishti.elements import ActionList
    from drishti.engine.unread_screen import TITLE

    session = FakeSession()
    command = line_at_1(session, element())
    session.list_for_action = lambda width, height: ActionList(unread=True)  # type: ignore[attr-defined]
    result = asyncio.run(ClientSink(session).execute(command, session.ring.newest()))
    assert result.error is not None
    assert result.error.startswith(TITLE), result.error
    assert "did not run" in result.error.lower(), result.error
    lowered = result.error.lower()
    assert "could not find" not in lowered, result.error
    assert "not found" not in lowered, result.error
    assert session.requests == [], "a line was sent against a screen nobody read"


def test_a_read_screen_still_goes_through() -> None:
    """The same session, without the unread state, sends the line as it always did."""
    session = FakeSession()
    command = line_at_1(session, element())
    session.elements.put(table(element(), name="t_new", seq=9))
    result = asyncio.run(ClientSink(session).execute(command, session.ring.newest()))
    assert result.error is None
    assert session.requests
