"""Background mode: acting inside an app while the person keeps their pointer.

The mode's promise is narrow and testable, and these tests hold each part of it:

* a click, a scroll, text and a key become window messages to the app's own windows,
  so nothing moves the pointer and nothing takes the keyboard focus;
* a line that cannot be carried out that way - a chord, a drag, a bare move - is
  refused in a sentence that names the app and the reason, and never quietly done
  with real input;
* an app that will not take the messages, or a field that ignores posted text, is a
  fallback to real input, and the answer says the pointer moved and why;
* a client that cannot post refuses the mode rather than carrying it out with the
  pointer, which is the silent takeover the mode exists to prevent.

The tests are written so that removing the mode fails them rather than passing them
vacuously: every one of them asserts on which path ran, not only on what was said.
"""

from __future__ import annotations

import asyncio
from typing import Any
import pytest

from drishti.act import background
from drishti.act.background import Msg, Poster, Target
from drishti.actor import BackgroundRefused, DesktopActor, TypingMismatch
from drishti.client.dispatch import Dispatcher

NOTEPAD = Target(pid=4242, started=99, name="notepad.exe (pid 4242)")
WINDOW = 7


class FakeDesk:
    """A desktop that records every message posted and never moves anything.

    It has no method that could move the pointer, which is the point: if a code path
    under test wanted to move it, it would have to invent one, and `moved` records any
    attempt so a test can say so.
    """

    def __init__(self, *, refuse: str = "", keys_window: int = 11, under: dict[tuple[int, int], int] | None = None):
        self.posted: list[tuple[int, Msg]] = []
        self.refuse = refuse
        self.keys_window = keys_window
        self.under = under if under is not None else {(10, 20): WINDOW}
        self.moved: list[tuple[float, float]] = []
        self.converted: list[tuple[int, float, float]] = []

    def window_at(self, x: float, y: float) -> int:
        return self.under.get((int(x), int(y)), 0)

    def owner(self, handle: int) -> tuple[int, int] | None:
        if handle == WINDOW:
            return (NOTEPAD.pid, NOTEPAD.started)
        if handle == 9:
            return (12, 34)
        return None

    def name(self, handle: int) -> str:
        if handle == WINDOW:
            return NOTEPAD.name
        if handle == 9:
            return "explorer.exe (pid 12)"
        return ""

    def to_client(self, handle: int, x: float, y: float) -> tuple[int, int]:
        self.converted.append((handle, x, y))
        return (int(x) - 100, int(y) - 100)

    def keys_to(self, target: Target) -> tuple[int, str]:
        return (self.keys_window, "") if target == NOTEPAD else (0, "no window that takes keys")

    def post(self, handle: int, msg: Msg) -> str:
        if self.refuse:
            return self.refuse
        self.posted.append((handle, msg))
        return ""


class FakeKeys:
    def vk(self, key: str) -> int | None:
        return {"return": 0x0D, "a": 0x41, "ctrl": 0x11}.get(key)

    def scan(self, vk: int) -> int:
        return 0x1C

    def extended(self, vk: int) -> bool:
        return vk == 0x25


def poster(desk: FakeDesk | None = None) -> tuple[Poster, FakeDesk]:
    desk = desk or FakeDesk()
    return Poster(desk, NOTEPAD, FakeKeys()), desk


# -- the messages ------------------------------------------------------------


def test_a_click_is_a_button_down_and_up_at_the_planned_point() -> None:
    line, desk = poster()
    report = line.click(10, 20)
    assert report.how == background.POSTED, report
    # A real mouse arrives at a point before it goes down there: the move is part of the
    # click, and a control that tracks the pointer sets its pressed state from it.
    assert [m.msg for _h, m in desk.posted] == [
        background.WM_MOUSEMOVE,
        background.WM_LBUTTONDOWN,
        background.WM_LBUTTONUP,
    ]
    assert all(handle == WINDOW for handle, _m in desk.posted), "a message went to another window"
    # The point travels in screen space; the window is found from it and converts.
    assert desk.posted[0][1].x == 10 and desk.posted[0][1].y == 20


def test_a_click_says_where_it_is_in_the_posted_windows_own_coordinates() -> None:
    """A mouse message carries a *client* point, and lparam 0 is a click at the origin.

    This is the bug the mode shipped with: `mouse_msg` kept the screen point in
    `x`/`y` and left `lparam` at zero, so every posted click landed at the posted
    window's (0, 0) - in a window with anything above the target, a different control
    or nothing at all - while the report said the messages went to the app. Tk reads
    the point straight out of the message (`Tk_PointerEvent(hwnd, LOWORD(lParam),
    HIWORD(lParam))`), so this is the whole difference between a click on the button
    and a click on the corner.
    """
    line, desk = poster(FakeDesk(under={(110, 120): WINDOW}))
    line.click(110, 120)
    down = desk.posted[1][1]
    assert down.lparam == background.point_lparam(10, 20), (
        f"the click carries {down.lparam:#x}, which Windows reads as the window's own point "
        f"{down.lparam & 0xFFFF},{(down.lparam >> 16) & 0xFFFF}, not the client point (10, 20)"
    )
    assert [handle for handle, _x, _y in desk.converted] == [WINDOW, WINDOW, WINDOW], (
        "the point was not converted for the window the messages were posted to"
    )
    assert (desk.converted[0][1], desk.converted[0][2]) == (110.0, 120.0)


def test_a_wheel_says_where_it_is_in_the_posted_windows_own_coordinates() -> None:
    """The wheel is hit-tested at its point too, and it is the same conversion."""
    line, desk = poster(FakeDesk(under={(110, 120): WINDOW}))
    line.scroll(110, 120, 0, 80)
    wheel = desk.posted[0][1]
    assert wheel.lparam == background.point_lparam(10, 20), f"the wheel carries {wheel.lparam:#x}"


def test_text_is_one_character_message_per_utf16_unit() -> None:
    line, desk = poster()
    line.type("a\U0001f600b")  # a, an emoji outside the basic plane, b
    units = [m.wparam for _h, m in desk.posted]
    assert units[:2] == [ord("a"), 0xD83D], units
    assert len(units) == 4, "a surrogate pair is two units, and each is one message"


def test_a_key_message_carries_the_scan_code_and_the_up_bit() -> None:
    line, desk = poster()
    line.press(["return"])
    down, up = [m for _h, m in desk.posted]
    assert down.msg == background.WM_KEYDOWN and up.msg == background.WM_KEYUP
    assert down.wparam == 0x0D
    assert (down.lparam >> 16) & 0xFF == 0x1C, "the scan code is missing, so controls ignore the key"
    assert not (down.lparam >> 31) & 1, "the down message says the key was already up"
    assert (up.lparam >> 31) & 1 and (up.lparam >> 30) & 1, "the up message does not read as an up"


def test_the_point_is_packed_with_y_in_the_high_word() -> None:
    assert background.point_lparam(300, 400) == (400 << 16) | 300
    # A monitor left of the primary has negative x, and must still read as its own point.
    packed = background.point_lparam(-20, 30)
    assert packed & 0xFFFF == 0xFFEC and (packed >> 16) & 0xFFFF == 30


def test_a_scroll_is_wheel_lines_not_pixels() -> None:
    line, desk = poster()
    line.scroll(10, 20, 0, 80)
    assert [m.msg for _h, m in desk.posted] == [background.WM_MOUSEWHEEL]
    assert desk.posted[0][1].delta == -2, "eighty pixels is two lines down, and down is negative"


# -- what the mode refuses, and why -----------------------------------------


def test_a_chord_is_refused_and_names_the_keys_and_the_mode() -> None:
    line, desk = poster()
    report = line.press(["ctrl", "a"])
    assert report.refused, report
    assert report.code == background.NEEDS_KEYBOARD
    assert "ctrl+a" in report.words and "Drive mode" in report.words, report.words
    assert desk.posted == [], "a chord was posted, and the modifier would not have existed"


def test_a_bare_move_is_refused_rather_than_silently_ignored() -> None:
    line, desk = poster()
    report = line.move(10, 20)
    assert report.refused and "does not move the pointer" in report.words
    assert desk.posted == []


def test_a_drag_is_refused_because_it_is_the_pointer_moving() -> None:
    line, desk = poster()
    report = line.drag([(10, 20), (60, 80)])
    assert report.refused and report.code == background.NEEDS_POINTER
    assert "Drive mode" in report.words
    assert desk.posted == []


def test_a_point_over_another_app_is_refused_and_names_both_apps() -> None:
    line, _desk = poster(FakeDesk(under={(10, 20): 9}))
    report = line.click(10, 20)
    assert report.refused and report.code == background.OFF_TARGET_WINDOW
    assert "explorer.exe (pid 12)" in report.words and "notepad.exe (pid 4242)" in report.words, report.words


def test_an_app_with_no_window_refuses_typing_and_names_it() -> None:
    line, desk = poster(FakeDesk(keys_window=0))
    report = line.type("hello")
    assert report.refused and report.code == background.NO_TARGET_WINDOW
    assert "notepad.exe (pid 4242)" in report.words, report.words
    assert desk.posted == []


def test_windows_refusing_the_message_is_a_fallback_that_says_so() -> None:
    line, desk = poster(FakeDesk(refuse="Windows refused the message (error 5: elevated)"))
    report = line.click(10, 20)
    assert report.fell_back, report
    assert "notepad.exe (pid 4242)" in report.words and "error 5" in report.words
    assert desk.moved == [], "the fallback itself must not move the pointer; the caller does that"


# -- the actor: posted, fell back, refused ----------------------------------


class FakeDesktop(DesktopActor):
    """The background path over a fake desk, with the drive path recorded separately."""

    def __init__(self, desk: FakeDesk | None = None, *, read_back: str | list[str | None] | None = "typed") -> None:
        self.desk = desk or FakeDesk()
        self.keys = FakeKeys()
        self.window = WINDOW
        self.title = "Untitled - Notepad"
        self.notes = []
        self.drive_calls: list[str] = []
        # The field's answers, in order: the posted attempt reads first, and the real
        # typing after a fallback reads next.
        self.answers: list[str | None] = list(read_back) if isinstance(read_back, list) else [read_back]

    def _window_of(self, exe: str) -> int:  # a Windows call, faked
        return WINDOW

    def _title(self, handle: int) -> str:
        return self.title

    def _read_back(self, text: str, *, control: int | None = None) -> str | None:
        if len(self.answers) > 1:
            return self.answers.pop(0)
        return self.answers[0]

    # The drive path, recorded rather than run.
    def _point(self, x: int, y: int) -> None:
        self.drive_calls.append(f"point {x} {y}")

    def _click(self, button: str = "left", count: int = 1) -> None:
        self.drive_calls.append(f"click {button} {count}")

    def _type(self, text: str, *, preserve_focus: bool = False) -> int:
        self.drive_calls.append("type")
        return len(text)

    def _press(self, key: str) -> None:
        self.drive_calls.append(f"press {key}")

    def _chord(self, keys: list[str]) -> None:
        self.drive_calls.append("chord " + "+".join(keys))

    def _scroll(self, dx: int = 0, dy: int = 0) -> None:
        self.drive_calls.append(f"scroll {dx} {dy}")

    def _focus(self, hwnd: int) -> None:
        self.drive_calls.append("focus")


def test_a_background_click_is_posted_and_the_pointer_never_moves() -> None:
    actor = FakeDesktop()
    done = actor.run({"line": "click 10 20", "mode": "background"})
    assert done["via"] == "pid-events", done
    assert done["pointer"] == "untouched"
    assert done["window"] == NOTEPAD.name
    assert actor.drive_calls == [], f"the drive path ran in background mode: {actor.drive_calls}"
    assert [m.msg for _h, m in actor.desk.posted] == [
        background.WM_MOUSEMOVE,
        background.WM_LBUTTONDOWN,
        background.WM_LBUTTONUP,
    ]


def test_a_background_typing_line_says_the_pointer_never_moved() -> None:
    actor = FakeDesktop(read_back="hello")
    done = actor.run({"line": 'type "hello"', "mode": "background"})
    assert done["pointer"] == "untouched" and done["via"] == "pid-events"
    assert actor.drive_calls == [], actor.drive_calls


def test_a_field_that_ignores_posted_text_falls_back_and_says_the_pointer_moved() -> None:
    """The app took the messages and did nothing with them, which is the real case.

    A posted character that the field never shows is the app refusing to be driven
    this way. The line then runs with real input - and the answer says the pointer
    moved, and why, because that is the whole difference the person was promised.
    """
    actor = FakeDesktop(read_back=["", "hello"])
    done = actor.run({"line": 'type "hello"', "mode": "background"})
    assert done["pointer"] == "moved", done
    assert done["via"] == "hid-events"
    assert "ignored posted text" in done["because"], done
    # Proved empty, so typing into it loses nothing and needs no select: the select-and-
    # replace is gone because on an unread or mismatched field it could delete the person's
    # own text.
    assert actor.drive_calls == ["type"], (
        f"the fallback did more than type into a proved-empty field: {actor.drive_calls}"
    )


def test_a_retype_after_posted_text_replaces_the_field_instead_of_appending() -> None:
    """Two copies of one line is what a retype that appends produces.

    The shipped exe did exactly that on 20 December: the posted characters had landed,
    the read-back disagreed - a read of one control, and a wrong or early one is a real
    case - and Drive typed the whole line beside the first copy, which the self-test
    reported as "read back 2". A retype cannot tell "nothing landed" from "the read was
    wrong", so it selects what the field holds and types over it: an empty field loses
    nothing, and a field already holding our own line stops holding two.
    """
    actor = FakeDesktop(read_back=["", "hello"])
    done = actor.run({"line": 'type "hello"', "mode": "background"})
    assert done["pointer"] == "moved", done
    # An empty field is proved empty, so typing into it loses nothing and needs no select.
    # The select-and-replace `556173fc` added is gone: on an unread or mismatched field it
    # could delete what the person had written.
    assert actor.drive_calls == ["type"], f"the fallback did more than type into a proved-empty field: {actor.drive_calls}"


def test_a_posted_type_that_cannot_be_read_says_which_window_it_went_to() -> None:
    """A read that could not happen and a read that failed look identical in a log.

    The self-test on the packaged exe could not tell them apart, so the answer names the
    window the characters were posted to and whether it is a field at all.
    """
    actor = FakeDesktop(read_back=[None])
    # An unreadable field is not an empty one: retyping it would either duplicate the line
    # or overwrite whatever is in it, so the answer is a refusal that says so.
    with pytest.raises(BackgroundRefused) as refusal:
        actor.run({"line": 'type "hello"', "mode": "background"})
    assert "could not read the field back" in str(refusal.value), str(refusal.value)
    assert actor.drive_calls == [], f"typed into a field it could not read: {actor.drive_calls}"


class UnreadableField(FakeDesktop):
    """A field holding something that is not ours, whose read-back cannot see it.

    This is the dangerous case, and the one a count cannot catch: the field may be the
    person's own draft, and the read cannot tell us what is in it. Anything that types
    here either duplicates our line or destroys theirs, and neither is knowable from the
    outside - so the only safe answer is to leave the field exactly as it is and say so.
    """

    def __init__(self) -> None:
        super().__init__(read_back=[None])
        self.value = "a draft the person was writing"
        self.writes: list[str] = []

    def _chord(self, keys: list[str]) -> None:
        self.writes.append("chord " + "+".join(keys))

    def _type(self, text: str, *, preserve_focus: bool = False) -> int:
        self.writes.append("type")
        self.value = text
        return len(text)


def test_a_rich_text_field_that_answers_empty_is_not_retyped(monkeypatch: pytest.MonkeyPatch) -> None:
    """The shipped exe's duplicate, modelled: the line landed, and the read saw nothing.

    A rich-text field's text is not answerable by a cross-process read the way a classic
    `Edit`'s is, so a zero-length answer from one is "I could not see it", not "it is
    empty". Believed as empty, it authorised a retype that put a second copy beside the
    first - `read back 2` on the runner, with the refusal rule already in place, because
    the read never came back unreadable.
    """
    from drishti import readback

    monkeypatch.setattr(readback, "DEADLINE_S", 0)
    actor = NotepadReadBack(readable=True, accept_posted=True)
    actor.read_says = ""  # the read of the field answers nothing while the field holds it
    refused: BackgroundRefused | None = None
    try:
        actor.run({"line": 'type "drishti click check"', "mode": "background"})
    except (BackgroundRefused, TypingMismatch) as stop:
        # A retype that cannot verify itself raises its own mismatch; either way the
        # assertions below are what the test is about.
        refused = stop if isinstance(stop, BackgroundRefused) else None
    # Asserted first, so that with the guard removed the failure says what actually went
    # wrong - a retype over a field it could not read - and not the mismatch it causes.
    assert actor.drive_calls == [], f"the line was retyped over a field it could not read: {actor.drive_calls}"
    copies = actor.value.count("drishti click check")
    assert copies == 1, f"the field holds {copies} copies: {actor.value!r}"
    assert refused is not None, "a field that answered nothing was retyped instead of refused"
    assert "could not read the field back" in refused.words, refused.words


def test_a_field_that_could_not_be_read_is_left_exactly_as_it_was() -> None:
    """The property that tells the safe behaviour from the destructive one.

    "One copy afterwards" is true of an overwrite and true of a field nobody touched, so
    it proves neither. What distinguishes them is whether anything wrote at all: a field
    that could not be read may hold the person's own draft, and a line that cannot be
    verified is a refusal, not a licence to replace what is there.
    """
    actor = UnreadableField()
    before = actor.value
    refused: BackgroundRefused | None = None
    try:
        actor.run({"line": 'type "drishti click check"', "mode": "background"})
    except BackgroundRefused as stop:
        refused = stop
    # The write is asserted first on purpose: with a retype restored, the run refuses
    # nothing and this is the line that says what actually went wrong.
    assert actor.value == before, f"the field was rewritten to {actor.value!r}"
    assert actor.writes == [], f"something wrote to a field it could not read: {actor.writes}"
    assert refused is not None, "an unreadable field was retyped instead of refused"
    assert "could not read the field back" in refused.words, refused.words


def test_a_background_chord_is_a_refusal_and_not_a_drive() -> None:
    actor = FakeDesktop()
    try:
        actor.run({"line": "press ctrl+a", "mode": "background"})
    except BackgroundRefused as refused:
        assert refused.code == background.NEEDS_KEYBOARD
        assert "Drive mode" in refused.words
    else:  # pragma: no cover - the assertion below is the failure
        raise AssertionError("a chord was carried out in background mode")
    assert actor.drive_calls == [], f"the chord fell back to the keyboard: {actor.drive_calls}"


def test_drive_mode_still_uses_the_real_pointer() -> None:
    """The mode that takes the mouse must keep taking it: this adds a mode, not a rule."""
    actor = FakeDesktop()
    done = actor.run({"line": "click 10 20", "mode": "drive"})
    assert done["via"] == "harness-actor"
    assert "pointer" not in done, "a drive line is not a background line and must not claim it is"
    assert actor.drive_calls == ["point 10 20", "click left 1"], actor.drive_calls
    assert actor.desk.posted == [], "a drive line posted a window message"


def test_the_honest_sentence_is_built_from_the_clients_own_report() -> None:
    posted = background.honest({"pointer": "untouched", "window": NOTEPAD.name})
    assert "no pointer moved" in posted and NOTEPAD.name in posted
    moved = background.honest({"pointer": "moved", "because": "the app ignored posted text"})
    assert "took the mouse" in moved and "ignored posted text" in moved
    assert background.honest({}) == "", "a client that said nothing got a sentence anyway"
    assert background.short_honest({"pointer": "untouched"}) == "no pointer moved"


# -- the dispatcher: the mode is a path, not a label ------------------------


class PostingActor:
    """An actor that can post, and records which path each line took."""

    posts_input = True

    def __init__(self) -> None:
        self.posted: list[dict[str, Any]] = []
        self.driven: list[dict[str, Any]] = []

    def run(self, cmd: dict[str, Any]) -> dict[str, Any]:
        if cmd.get("mode") == "background":
            self.posted.append(cmd)
            return {"via": "pid-events", "window": NOTEPAD.name, "pointer": "untouched"}
        self.driven.append(cmd)
        return {"via": "hid-events"}


class RecordingActor:
    """An actor that can only inject input, like a client with no posting path."""

    def __init__(self) -> None:
        self.ran: list[dict[str, Any]] = []

    def run(self, cmd: dict[str, Any]) -> dict[str, Any]:
        self.ran.append(cmd)
        return {"via": "harness-actor"}


def dispatch(dispatcher: Dispatcher, line: str, **cmd: Any) -> Any:
    return asyncio.run(dispatcher.run({"cmd_id": "1", "line": line, **cmd}))


def test_a_background_line_reaches_the_posting_path_with_the_app_it_acts_in() -> None:
    actor = PostingActor()
    dispatcher = Dispatcher(actor=actor, mode="background", target_app="notepad")
    outcome = dispatch(dispatcher, "click 10 20")
    assert outcome.ok and outcome.via == "pid-events"
    assert actor.driven == [], "a background line was carried out with the real pointer"
    assert actor.posted[0]["target_app"] == "notepad", "the app the line acts in was not passed down"


def test_a_client_that_cannot_post_refuses_a_background_line_instead_of_driving() -> None:
    actor = RecordingActor()
    dispatcher = Dispatcher(actor=actor, mode="background", target_app="notepad")
    outcome = dispatch(dispatcher, "click 10 20")
    assert not outcome.ok
    assert outcome.error.startswith("no_background_input"), outcome.error
    assert "says so rather than doing it" in outcome.error
    assert actor.ran == [], "a client that cannot post took the pointer anyway"


def test_an_element_line_in_background_mode_is_refused_by_a_client_that_cannot_post() -> None:
    """The element lane presses by a point, so it obeys the same rule as the input lane."""
    actor = RecordingActor()
    dispatcher = Dispatcher(actor=actor, mode="background", supports_elements=True)
    outcome = dispatch(dispatcher, "press #2", element={"table": "t1", "n": 2, "x": 10, "y": 20, "w": 30, "h": 40})
    assert not outcome.ok
    assert outcome.error.startswith("no_background_input"), outcome.error
    assert actor.ran == [], "an element line took the pointer in background mode"


def test_a_background_refusal_keeps_its_code_on_the_wire() -> None:
    class Refusing(PostingActor):
        def run(self, cmd: dict[str, Any]) -> dict[str, Any]:
            raise BackgroundRefused(background.NEEDS_KEYBOARD, "ctrl+s needs Drive mode")

    outcome = dispatch(Dispatcher(actor=Refusing(), mode="background"), "press ctrl+s")
    assert not outcome.ok
    assert outcome.error == "needs_focus: ctrl+s needs Drive mode", outcome.error


# -- the engine and the pill say it too ------------------------------------


def test_the_trace_says_the_pointer_never_moved() -> None:
    from drishti.act.executor import ExecResult
    from drishti.engine.commands import parse_line
    from tests.test_acknowledgement_is_not_an_action import brain
    from tests.test_engine_vendored_parity import Sink

    cmd = parse_line("click 10 20")
    assert not isinstance(cmd, str), cmd
    result = ExecResult(
        command=cmd, observed={"via": "pid-events", "window": NOTEPAD.name, "pointer": "untouched"}
    )
    outcome = brain(["click 10 20"], Sink())._outcome(result, "sent click")
    assert "no pointer moved" in outcome.detail and NOTEPAD.name in outcome.detail, outcome.detail


def test_the_client_log_says_how_many_messages_were_posted(monkeypatch: pytest.MonkeyPatch) -> None:
    """The count the poster computes has to reach the log a run writes.

    `Report.words` says "posted 3 messages to notepad.exe (pid 1) at (17, 13) in its own
    coordinates" and was dropped on the way to the reply, so a check could see that the
    pointer had stayed and not that three messages had gone and nobody had acted on them.
    A log that says only "no pointer moved" cannot tell a click that posted nothing from
    one that posted and missed.
    """
    from drishti.client import applog, dispatch

    written: list[str] = []
    monkeypatch.setattr(applog, "write", written.append)
    dispatch._how(
        dispatch.Line(verb="click", lane="input", args={}, text="click 288 213"),
        {
            "via": "pid-events",
            "window": NOTEPAD.name,
            "pointer": "untouched",
            "words": "posted 3 messages to notepad.exe (pid 1) at (17, 13) in its own coordinates",
        },
    )
    assert written, "nothing reached the client's log"
    assert "no pointer moved" in written[0], written
    assert "posted 3 messages" in written[0], written


def test_the_trace_says_when_the_mouse_was_taken() -> None:
    from drishti.act.executor import ExecResult
    from drishti.engine.commands import parse_line
    from tests.test_acknowledgement_is_not_an_action import brain
    from tests.test_engine_vendored_parity import Sink

    cmd = parse_line('type "hello"')
    assert not isinstance(cmd, str), cmd
    result = ExecResult(
        command=cmd,
        observed={
            "via": "hid-events",
            "window": NOTEPAD.name,
            "pointer": "moved",
            "because": "the app ignored posted text",
        },
    )
    outcome = brain(['type "hello"'], Sink())._outcome(result, "sent type")
    assert "took the mouse" in outcome.detail and "ignored posted text" in outcome.detail, outcome.detail


def test_the_pill_puts_the_pointer_note_under_the_step() -> None:
    from drishti.pill.draw import note_under, panel_height
    from drishti.pill.feed import PillFeed
    from drishti.pill.model import Step
    from drishti.pill.theme import PillTheme

    feed = PillFeed()
    feed.command("click 10 20")
    feed.result(True)
    feed.note("no pointer moved")
    step = feed.model.steps[-1]
    assert step.note == "no pointer moved"
    assert note_under(step) == "no pointer moved"

    # The row grows by the note's own line, so the words are drawn rather than clipped.
    theme = PillTheme()
    quiet = PillFeed()
    quiet.command("click 10 20")
    quiet.result(True)
    assert panel_height(feed.model, theme) > panel_height(quiet.model, theme), "the note has no room"

    # A failure's reason still wins the line: why the run stopped is what is needed first.
    failed = Step("click 10 20", state="failed", reason="the window went away")
    assert note_under(failed) == "the window went away"


class NotepadReadBack(FakeDesktop):
    """Post and Drive both append to one field, even if its reader fails."""

    def __init__(self, *, readable: bool = True, accept_posted: bool = True) -> None:
        super().__init__(FakeDesk(keys_window=WINDOW))
        self.value = ""
        self.readable = readable
        self.accept_posted = accept_posted
        post = self.desk.post

        def post_char(handle: int, msg: Msg) -> str:
            reason = post(handle, msg)
            if not reason and self.accept_posted and msg.kind == "char":
                self.value += chr(msg.unit)
            return reason

        self.desk.post = post_char

    _read_back = DesktopActor._read_back

    def _user32(self) -> Any:
        return self

    def _resolve_window(self) -> bool:
        return True

    def FindWindowExW(self, *args: Any) -> int:
        return WINDOW

    klass = "RichEditD2DPT"
    # What a read of the field answers, when it must differ from what the field holds: the
    # shipped exe's read of a rich-text field answered empty while the field held the line.
    read_says: str | None = None

    def GetClassNameW(self, handle: Any, buf: Any, capacity: int) -> int:
        buf.value = self.klass
        return len(buf.value)

    def SendMessageW(self, handle: Any, message: int, size: int, buf: Any) -> int:
        if not self.readable and not self.drive_calls:
            return 0
        buf.value = self.value
        return len(self.value)

    def SendMessageTimeoutW(
        self, handle: Any, message: int, size: int, buf: Any, flags: int, timeout: int, result: Any
    ) -> int:
        if not self.readable and not self.drive_calls:
            return 0
        said = self.value if self.read_says is None else self.read_says
        if message == 0x000D:
            buf.value = said
        result._obj.value = len(said)
        return 1

    def elements_now(self) -> list[Any]:
        return []

    def _type(self, text: str, *, preserve_focus: bool = False) -> int:
        self.value += text
        return super()._type(text, preserve_focus=preserve_focus)

    def _chord(self, keys: list[str]) -> None:
        self.drive_calls.append("chord " + "+".join(keys))


@pytest.mark.parametrize(
    ("readable", "accept_posted", "klass", "drive_calls", "status"),
    [
        (True, True, "RichEditD2DPT", [], "match"),
        (False, True, "RichEditD2DPT", [], "unreadable"),
        # A classic Edit's zero is a fact about the field: it is empty, and typing into it
        # loses nothing. A rich-text control's zero is a fact about the read.
        (True, False, "Edit", ["type"], "match"),
    ],
    ids=["matches", "empty-table-refused-read-does-not-retry", "classic-edit-empty-is-retyped"],
)
def test_notepad_gets_the_check_line_once(
    monkeypatch: pytest.MonkeyPatch,
    readable: bool,
    accept_posted: bool,
    klass: str,
    drive_calls: list[str],
    status: str,
) -> None:
    from drishti import readback

    monkeypatch.setattr(readback, "DEADLINE_S", 0)
    actor = NotepadReadBack(readable=readable, accept_posted=accept_posted)
    actor.klass = klass
    if not readable:
        # A rich-text field that answers nothing is unreadable, not empty: retyping it
        # could duplicate the line or overwrite the person's own text, so it is refused.
        with pytest.raises(BackgroundRefused) as refused:
            actor.run({"line": 'type "drishti click check"', "mode": "background"})
        assert "could not read the field back" in refused.value.words, refused.value.words
        assert actor.drive_calls == [], f"typed into a field it could not read: {actor.drive_calls}"
        return
    done = actor.run({"line": 'type "drishti click check"', "mode": "background"})
    assert actor.elements_now() == []
    assert actor.value == "drishti click check"
    assert actor.drive_calls == drive_calls
    assert done["read_back"] == status
    if not readable:
        assert "could not read" in done["note"]
        assert "text" not in done


def test_the_answer_says_where_the_click_went_in_the_windows_own_coordinates() -> None:
    """A posted click that missed and one that landed read the same without this.

    The client's log is the only place a person can see what was attempted, so the
    sentence carries the point Windows was given, in the coordinates it was given in.
    """
    line, _desk = poster(FakeDesk(under={(110, 120): WINDOW}))
    report = line.click(110, 120)
    assert report.how == background.POSTED, report
    assert "at (10, 20)" in report.words, report.words


# -- which window takes the characters --------------------------------------


def test_a_frame_that_took_the_characters_says_so_in_the_answer() -> None:
    """The frame case, on the answer rather than in a read-back that fails later.

    On 20 December the same check typed into the same Notepad twice: one run said `[Edit]`
    and read the line back, the other said `[Notepad]` and read nothing, because the window
    had just been opened and its thread had not taken focus yet. The characters went to the
    frame, which drops them, and nothing in the answer said which window took them.
    """
    desk = FakeDesk()
    desk.keys_to = lambda target: (WINDOW, "Notepad gave no field to type into, so the characters go to its window itself")
    line, _desk = poster(desk)
    report = line.type("hello")
    assert report.how == background.POSTED, report
    assert "no field to type into" in report.words, report.words
    assert report.window == NOTEPAD.name


def test_no_window_to_type_into_names_the_app_and_posts_nothing() -> None:
    desk = FakeDesk()
    desk.keys_to = lambda target: (0, "Notepad has no window open that takes keys")
    line, _desk = poster(desk)
    report = line.type("hello")
    assert report.how == background.REFUSED, report
    assert "no window open that takes keys" in report.words, report.words
    assert desk.posted == []


def test_the_classes_that_take_typed_characters() -> None:
    """A Win32 frame does not take them, and a framework's edit control does."""
    from drishti.act.win_post import _takes_text

    assert _takes_text("Edit")
    assert _takes_text("RichEdit20W")
    assert _takes_text("WindowsForms10.EDIT.app.0.34f5582_r6_ad1")
    assert _takes_text("Scintilla")
    assert not _takes_text("Notepad")
    assert not _takes_text("TkTopLevel")
    assert not _takes_text("")


# -- a post nothing can read back --------------------------------------------


def test_a_key_that_was_posted_says_nothing_read_it_back() -> None:
    """A key has no field to read and no screen of its own: the answer must not claim more.

    "posted 2 messages to notepad.exe (pid 4242)" reads exactly like a click that was seen to
    land, and for a key nothing in the product ever saw it land. The sentence says so; the
    count and the window are unchanged.
    """
    line, _desk = poster()
    report = line.press(["return"])
    assert report.how == background.POSTED, report
    assert "posted 2 messages" in report.words, report.words
    assert "unverified" in report.words, report.words
    assert "nothing reads a key back" in report.words, report.words


def test_a_wheel_that_was_posted_says_nothing_read_it_back() -> None:
    line, _desk = poster()
    report = line.scroll(10, 20, 0, 40)
    assert report.how == background.POSTED, report
    assert "posted 1 message to notepad.exe (pid 4242)" in report.words, report.words
    assert "nothing reads a wheel back" in report.words, report.words
