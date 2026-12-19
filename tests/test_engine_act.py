"""What the act package does, pinned before it moves into our tree.

The act package is the part that touches the machine: it turns a validated
command into OS input events, posts them through a backend, and lets the user's
own typing interrupt it. Every rule here is either arithmetic a person can check
on screen (where a click lands, how far a scroll goes, which key goes down with
which flags) or a safety rule (never leave a key held, never drop the events the
CLI was told were posted).

The package is named once, so pointing ACT at our package runs the same tests.
"""

from __future__ import annotations

import importlib
import os
import sys
from typing import Any

import pytest

from drishti.engine.commands import Command
from drishti.engine.keys import KEY_CODES, MODIFIERS
from drishti.engine.mapping import Mapping
from drishti.engine.types import Frame
from drishti.killswitch import KillSwitch

ACT = os.environ.get("DRISHTI_ACT_PACKAGE", "drishti.act")


def sub(name: str) -> Any:
    return importlib.import_module(f"{ACT}.{name}")


def frame(width: int = 1000, height: int = 500) -> Frame:
    return Frame(jpeg=b"", width=width, height=height, t=0.0)


def cmd(verb: str, **args: Any) -> Command:
    return Command(verb=verb, args=args, raw=f"{verb} {args}")


def mapping() -> Mapping:
    return Mapping.for_frame(frame())


# ---------------------------------------------------------------- the event


def test_an_event_describes_a_move_that_has_a_point() -> None:
    events = sub("events")
    assert events.OSEvent("mouse_move", 10.0, 20.5).describe() == "mouse_move(10.0,20.5)"


def test_an_event_describes_a_move_with_no_point_as_the_cursor() -> None:
    """A hold or release goes where the pointer already is, so it says so."""
    events = sub("events")
    assert events.OSEvent("mouse_move").describe() == "mouse_move(cursor)"


def test_a_click_description_carries_the_button_and_the_click_number() -> None:
    events = sub("events")
    ev = events.OSEvent("mouse_down", 1.0, 2.0, button="right", click_state=2)
    assert ev.describe() == "mouse_down(1.0,2.0) right n=2"


def test_a_key_description_shows_the_name_and_the_code() -> None:
    events = sub("events")
    ev = events.OSEvent("key_down", keycode=0x0D, key="return")
    assert ev.describe() == "key_down(return=0x0d)"


def test_a_long_typed_chunk_is_shortened_in_its_description() -> None:
    events = sub("events")
    text = "x" * 60
    described = events.OSEvent("unicode", text=text).describe()
    assert described.startswith("unicode('" + "x" * 40)
    assert described.endswith("...)")


def test_a_scroll_description_shows_both_deltas() -> None:
    events = sub("events")
    assert events.OSEvent("scroll", 3.0, 4.0, dx=1, dy=-2).describe() == "scroll(3.0,4.0 dx=1 dy=-2)"


def test_a_sleep_description_shows_milliseconds() -> None:
    events = sub("events")
    assert events.OSEvent("sleep", ms=50).describe() == "sleep(50ms)"


# ------------------------------------------------------------ what is held


def test_nothing_held_says_none() -> None:
    assert sub("events").HeldState().describe() == "none"


def test_held_state_reports_only_modifiers_as_flags() -> None:
    events = sub("events")
    held = events.HeldState(keys=["shift", "a"])
    assert held.modifiers == ["shift"]
    assert held.flags == events.flags_for(["shift"])


def test_held_state_describes_keys_in_press_order_and_the_button_last() -> None:
    events = sub("events")
    assert events.HeldState(keys=["shift", "a"], button="left").describe() == "shift, a, mouse:left"


# ------------------------------------------------------- command -> events


def test_a_pointer_command_without_a_frame_mapping_is_refused() -> None:
    events = sub("events")
    with pytest.raises(ValueError):
        events.plan_events(cmd("move", x=1, y=2), None, events.HeldState())


def test_a_move_becomes_one_move_at_the_mapped_point() -> None:
    events = sub("events")
    evs = events.plan_events(cmd("move", x=100, y=100), mapping(), events.HeldState())
    assert [e.kind for e in evs] == ["mouse_move"]
    assert (evs[0].x, evs[0].y) == mapping().to_global(100, 100)


def test_a_move_with_a_button_held_is_a_drag() -> None:
    """Dragging is not a separate verb: it is a move while the button is down."""
    events = sub("events")
    held = events.HeldState(button="left")
    evs = events.plan_events(cmd("move", x=10, y=10), mapping(), held)
    assert [e.kind for e in evs] == ["mouse_drag"]
    assert evs[0].button == "left"


def test_a_click_moves_first_then_presses_and_releases() -> None:
    events = sub("events")
    evs = events.plan_events(cmd("click", x=10, y=10), mapping(), events.HeldState())
    assert [e.kind for e in evs] == ["mouse_move", "mouse_down", "mouse_up"]
    assert [e.click_state for e in evs[1:]] == [1, 1]


def test_a_double_click_presses_twice_with_rising_click_numbers() -> None:
    events = sub("events")
    evs = events.plan_events(cmd("double", x=10, y=10), mapping(), events.HeldState())
    assert [e.click_state for e in evs[1:]] == [1, 1, 2, 2]


def test_a_click_can_ask_for_three_presses() -> None:
    events = sub("events")
    evs = events.plan_events(cmd("click", x=10, y=10, count=3), mapping(), events.HeldState())
    assert [e.click_state for e in evs[1:]] == [1, 1, 2, 2, 3, 3]


def test_a_drag_moves_presses_travels_and_lets_go() -> None:
    events = sub("events")
    evs = events.plan_events(cmd("drag", x1=0, y1=0, x2=100, y2=100), mapping(), events.HeldState())
    assert [e.kind for e in evs if e.kind != "sleep"] == (
        ["mouse_move", "mouse_down"] + ["mouse_drag"] * 8 + ["mouse_up"]
    )
    assert (evs[-1].x, evs[-1].y) == mapping().to_global(100, 100)


def test_a_scroll_turns_pixels_into_lines_against_the_wheel_direction() -> None:
    """Screenshot pixels are positive downwards; wheel lines are negative downwards."""
    events = sub("events")
    evs = events.plan_events(cmd("scroll", x=1, y=1, dy=120, dx=0), mapping(), events.HeldState())
    assert evs[-1].kind == "scroll"
    assert evs[-1].dy == -3, "120 px at 40 px a line is three lines down"


def test_a_scroll_smaller_than_a_line_still_scrolls_one() -> None:
    events = sub("events")
    evs = events.plan_events(cmd("scroll", x=1, y=1, dy=5, dx=-5), mapping(), events.HeldState())
    assert (evs[-1].dy, evs[-1].dx) == (-1, 1), "a nudge is still a line, in the right direction"


def test_typing_is_chunked_into_twenty_unit_pieces() -> None:
    events = sub("events")
    evs = events.plan_events(cmd("type", text="a" * 45), mapping(), events.HeldState())
    assert [len(e.text) for e in evs] == [20, 20, 5]


def test_typing_carries_the_modifiers_held_at_the_time() -> None:
    events = sub("events")
    held = events.HeldState(keys=["shift"])
    evs = events.plan_events(cmd("type", text="A"), mapping(), held)
    assert evs[0].flags == events.flags_for(["shift"])


def test_a_press_holds_the_modifiers_around_the_main_key() -> None:
    events = sub("events")
    evs = events.plan_events(cmd("press", keys=["cmd", "shift", "t"]), mapping(), events.HeldState())
    assert [(e.kind, e.key) for e in evs] == [
        ("key_down", "cmd"),
        ("key_down", "shift"),
        ("key_down", "t"),
        ("key_up", "t"),
        ("key_up", "shift"),
        ("key_up", "cmd"),
    ]


def test_the_modifier_flags_are_raised_as_each_one_goes_down_and_lowered_on_the_way_out() -> None:
    events = sub("events")
    evs = events.plan_events(cmd("press", keys=["shift", "a"]), mapping(), events.HeldState())
    down, main, up = evs[0], evs[1], evs[-1]
    assert down.flags == events.flags_for(["shift"])
    assert main.flags == events.flags_for(["shift"])
    assert up.flags == 0, "nothing is held once shift is back up"


def test_a_function_key_presses_the_macos_code_for_it() -> None:
    events = sub("events")
    evs = events.plan_events(cmd("press", keys=["f12"]), mapping(), events.HeldState())
    assert [(e.kind, e.key, e.keycode) for e in evs] == [("key_down", "f12", 111), ("key_up", "f12", 111)]


def test_a_function_key_macos_has_no_code_for_is_refused_with_the_reason() -> None:
    """F13 to F24 are canonical names and macOS cannot press them.

    A refusal that says which key and why is better than a key that silently does
    nothing, which is what a code table with a hole in it would post.
    """
    events = sub("events")
    with pytest.raises(ValueError, match=r"unavailable key on macOS: 'f13'"):
        events.plan_events(cmd("press", keys=["f13"]), mapping(), events.HeldState())


def test_holding_a_key_twice_holds_it_once() -> None:
    events = sub("events")
    held = events.HeldState()
    first = events.plan_events(cmd("hold", key="shift"), mapping(), held)
    second = events.plan_events(cmd("hold", key="shift"), mapping(), held)
    assert [e.kind for e in first] == ["key_down"]
    assert second == []
    assert held.keys == ["shift"]


def test_holding_the_mouse_presses_where_the_pointer_is() -> None:
    events = sub("events")
    held = events.HeldState()
    evs = events.plan_events(cmd("hold", key="mouse", button="right"), mapping(), held)
    assert [(e.kind, e.button, e.x) for e in evs] == [("mouse_down", "right", None)]
    assert held.button == "right"


def test_releasing_a_key_that_is_not_held_posts_nothing() -> None:
    events = sub("events")
    assert events.plan_events(cmd("release", key="shift"), mapping(), events.HeldState()) == []


def test_releasing_all_lets_go_of_the_button_and_every_key_in_reverse() -> None:
    events = sub("events")
    held = events.HeldState(keys=["shift", "a"], button="left")
    evs = events.plan_events(cmd("release", key="all"), mapping(), held)
    assert [(e.kind, e.key if e.kind.startswith("key") else e.button) for e in evs] == [
        ("mouse_up", "left"),
        ("key_up", "a"),
        ("key_up", "shift"),
    ]
    assert held.keys == [] and held.button is None


def test_a_wait_becomes_a_sleep() -> None:
    events = sub("events")
    assert [e.ms for e in events.plan_events(cmd("wait", ms=250), mapping(), events.HeldState())] == [250]


@pytest.mark.parametrize("verb", ["say", "done", "note", "task", "inspect"])
def test_a_line_that_is_not_input_posts_nothing(verb: str) -> None:
    events = sub("events")
    assert events.plan_events(cmd(verb), mapping(), events.HeldState()) == []


def test_every_key_the_grammar_names_has_a_code() -> None:
    events = sub("events")
    assert set(events.KEY_CODES) == set(KEY_CODES)
    assert set(events.MODIFIERS) == set(MODIFIERS)


# --------------------------------------------------------------- executor


class Recording:
    """A backend that remembers what was posted."""

    name = "recording"

    def __init__(self) -> None:
        self.posted: list[Any] = []

    def post(self, ev: Any) -> None:
        self.posted.append(ev)


def executor(live: bool = False, killswitch: Any = None) -> tuple[Any, Recording]:
    mod = sub("executor")
    backend = Recording()
    clock = importlib.import_module("drishti.clock").SessionClock()
    return mod.Executor(backend, clock, killswitch=killswitch, live=live), backend


def run(ex: Any, command: Command, fr: Frame | None = None) -> Any:
    import asyncio

    return asyncio.run(ex.execute(command, frame() if fr is None else fr))


def test_an_element_command_is_refused_without_a_client_that_sent_elements() -> None:
    ex, backend = executor()
    res = run(ex, cmd("el_press", ref=1))
    assert res.error == "element commands need a client with an element table"
    assert backend.posted == []


def test_opening_an_app_needs_the_app_client_when_live() -> None:
    """Opening apps and folders is the app client's job; the engine refuses in live mode."""
    ex, _backend = executor(live=True)
    assert run(ex, cmd("open", target="Finder")).error == "open needs the Drishti app client"


def test_copying_needs_the_app_client_when_live() -> None:
    ex, _backend = executor(live=True)
    assert run(ex, cmd("copy")).error == "copy needs the Drishti app client"


def test_a_line_with_no_input_is_stamped_and_posts_nothing() -> None:
    ex, backend = executor()
    res = run(ex, cmd("say", text="hello"))
    assert res.error is None and res.events == [] and backend.posted == []
    assert res.posted_t is not None


def test_a_planned_line_is_posted_to_the_backend() -> None:
    ex, backend = executor()
    res = run(ex, cmd("click", x=10, y=10))
    assert [e.kind for e in backend.posted] == ["mouse_move", "mouse_down", "mouse_up"]
    assert res.events == backend.posted
    assert res.injected is False, "a dry run injected nothing"


def test_a_pointer_command_with_no_frame_is_an_error_not_a_crash() -> None:
    """A pointer line with no screenshot to map from is refused, not posted blind."""
    import asyncio

    ex, backend = executor()
    res = asyncio.run(ex.execute(cmd("click", x=10, y=10), None))
    assert res.error and backend.posted == []


def test_the_kill_switch_stops_the_line_partway_and_drops_the_unsent_tail() -> None:
    killswitch = KillSwitch()
    ex, backend = executor(live=True, killswitch=killswitch)

    class StopsAfterOne(Recording):
        def post(self, ev: Any) -> None:
            super().post(ev)
            killswitch.trigger("stopped by a person")

    ex.backend = StopsAfterOne()
    res = run(ex, cmd("click", x=10, y=10))
    assert res.error == "stopped by kill switch"
    assert len(res.events) == 1, "live: the events the CLI is told were posted are only the ones that went"


def test_a_dry_run_does_not_report_events_that_were_never_posted() -> None:
    """The result is what the CLI is told was posted, in dry-run as in live."""
    killswitch = KillSwitch()
    ex, _backend = executor(killswitch=killswitch)

    class StopsAfterOne(Recording):
        def post(self, ev: Any) -> None:
            super().post(ev)
            killswitch.trigger("stopped by a person")

    ex.backend = StopsAfterOne()
    res = run(ex, cmd("click", x=10, y=10))
    assert res.error == "stopped by kill switch"
    assert len(res.events) == 1, "the two events that never reached the backend are not reported"


def test_a_release_lets_go_even_after_the_kill_switch() -> None:
    """It only lets go: a stop must never leave a key or button held."""
    killswitch = KillSwitch()
    ex, backend = executor(killswitch=killswitch)
    ex.held.keys = ["shift"]
    ex.held.button = "left"
    ex.pointer = (5.0, 6.0)
    ex.pressed_at = (5.0, 6.0)
    killswitch.trigger("stopped")
    evs = ex.release_all()
    assert [e.kind for e in evs] == ["mouse_drag", "mouse_up", "key_up"]
    assert [(e.x, e.y) for e in evs[:2]] == [(5.0, 6.0)] * 2, (
        "a button fires where it is released, so it is dragged back and let go there"
    )
    assert evs[2].x is None, "a key goes up wherever the pointer is"
    assert ex.held.keys == [] and ex.held.button is None


def test_typing_that_the_user_interrupts_is_reported() -> None:
    """A person typing during a long paste wins: the rest of the text is dropped."""
    seen = {"user_events": 0}

    class Counting(Recording):
        def post(self, ev: Any) -> None:
            super().post(ev)
            seen["user_events"] += 1  # the user's next keystroke lands between chunks

    ex, _backend = executor(live=True)
    ex.backend = Counting()
    ex.user_event_count = lambda: seen["user_events"]
    res = run(ex, cmd("type", text="a" * 60))
    assert res.error == "typing interrupted by user input"
    assert len(ex.backend.posted) == 1, "only the chunk already sent went out"
    assert ex.backend.posted[0].text == "a" * 20


def test_a_post_that_raises_lets_go_of_everything_and_reports() -> None:
    ex, _backend = executor()

    class Fails(Recording):
        def post(self, ev: Any) -> None:
            raise OSError("the backend refused")

    ex.backend = Fails()
    with pytest.raises(OSError):
        run(ex, cmd("press", keys=["shift", "a"]))
    assert ex.held.keys == []


# --------------------------------------------------------------- backends


def test_the_dry_run_backend_only_records() -> None:
    backend = sub("backend")
    events = sub("events")
    dry = backend.DryRunBackend()
    ev = events.OSEvent("mouse_move", 1.0, 2.0)
    dry.post(ev)
    assert dry.posted == [ev] and dry.name == "dry-run"


def test_a_dry_run_ask_gets_the_dry_run_backend() -> None:
    assert sub("backend").make_input_backend(live=False).name == "dry-run"


@pytest.mark.skipif(sys.platform == "win32", reason="this is the other platform's path")
def test_live_input_on_a_platform_with_no_backend_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    """macOS has no input backend yet, and reaching for a framework would hide that.

    Linux is no longer this test's subject: it has a backend (act/linux.py), and
    tests/test_act_linux.py proves it by clicking a real control. What is left is
    the platform that genuinely has nothing, which must say so in words.
    """
    monkeypatch.setattr(sys, "platform", "darwin")
    with pytest.raises(RuntimeError, match="no backend on darwin"):
        sub("backend").live_backend()


def test_a_live_ask_on_windows_gets_the_sendinput_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    backend = sub("backend")
    windows = sub("windows")
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(windows, "WindowsBackend", lambda: type("W", (), {"name": "sendinput"})())
    assert backend.live_backend().name == "sendinput"


# ---------------------------------------------------------- the win32 side


def test_a_point_is_scaled_into_the_sendinput_range() -> None:
    windows = sub("windows")
    assert windows.normalize_absolute(0, 0, 0, 0, 1920, 1080) == (0, 0)
    assert windows.normalize_absolute(1919, 1079, 0, 0, 1920, 1080) == (65535, 65535)


def test_a_point_outside_the_desktop_is_clamped_in() -> None:
    windows = sub("windows")
    assert windows.normalize_absolute(-50, 5000, 0, 0, 1920, 1080) == (0, 65535)


def test_a_desktop_with_no_span_scales_to_zero_rather_than_dividing_by_it() -> None:
    windows = sub("windows")
    assert windows.normalize_absolute(10, 10, 0, 0, 1, 1) == (0, 0)


def test_a_second_display_to_the_left_scales_from_its_own_origin() -> None:
    windows = sub("windows")
    left, _ = windows.normalize_absolute(-1280, 0, -1280, 0, 2560, 1080)
    assert left == 0, "the leftmost pixel of the virtual desktop is the start of the range"


def test_the_only_key_with_no_windows_code_is_the_one_windows_does_not_have() -> None:
    """`fn` exists in the shared grammar for the Mac keyboard and nowhere on Windows."""
    windows = sub("windows")
    assert sorted(set(KEY_CODES) - set(windows.VK_NAMES)) == ["fn"]


def test_windows_presses_every_function_key_the_grammar_accepts() -> None:
    windows = sub("windows")
    assert windows.VK_NAMES["f5"] == 0x74
    assert windows.VK_NAMES["f13"] == 0x7C
    assert windows.VK_NAMES["f24"] == 0x87


def test_the_only_name_windows_has_no_code_for_is_the_one_windows_does_not_have() -> None:
    from drishti.engine.keys import KEY_NAMES

    windows = sub("windows")
    assert sorted(set(KEY_NAMES) - set(windows.VK_NAMES)) == ["fn"]


def test_a_bad_button_is_refused_before_the_pointer_moves() -> None:
    """The refusal must not leave the cursor somewhere the user did not ask for."""
    windows = sub("windows")
    backend = windows.WindowsBackend.__new__(windows.WindowsBackend)
    sent: list[int] = []

    class User32:
        def GetSystemMetrics(self, index: int) -> int:
            return {76: 0, 77: 0, 78: 1920, 79: 1080}[index]

        def SendInput(self, count: int, array: Any, size: int) -> int:
            sent.append(count)
            return count

    backend._user32 = User32()
    with pytest.raises(ValueError):
        backend.post(sub("events").OSEvent("mouse_down", 10.0, 10.0, button="thumb"))
    assert sent == [], "nothing was sent, so the pointer did not move to the point"


def test_pressing_a_key_windows_has_no_code_for_is_refused_rather_than_sent_as_another() -> None:
    windows = sub("windows")
    backend = windows.WindowsBackend.__new__(windows.WindowsBackend)
    with pytest.raises(ValueError):
        backend.post(sub("events").OSEvent("key_down", key="fn", keycode=0x3F))


def test_the_keys_that_need_the_extended_flag_are_listed() -> None:
    windows = sub("windows")
    assert {0x25, 0x26, 0x27, 0x28, 0x2E, 0x5B, 0x5C} <= windows.EXTENDED_VKS


def test_an_unknown_button_is_refused_rather_than_sent_as_something_else() -> None:
    windows = sub("windows")
    backend = windows.WindowsBackend.__new__(windows.WindowsBackend)
    events = sub("events")
    with pytest.raises(ValueError):
        # No point on the event: with one, the pointer is moved there first and
        # the refusal comes after, which is how the vendored backend behaves.
        backend.post(events.OSEvent("mouse_down", button="thumb"))


# -------------------------------------------------------------- the monitor


def monitor(monkeypatch: pytest.MonkeyPatch) -> Any:
    interrupt = sub("interrupt")
    killswitch = KillSwitch()
    return interrupt.UserInputMonitor(killswitch)


def test_our_own_injected_input_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    m = monitor(monkeypatch)
    m.handle("key_down", 0x41, tagged=True, now=10.0)
    assert m.user_events == 0 and m.last_user_input is None


def test_a_real_key_press_counts_as_user_input(monkeypatch: pytest.MonkeyPatch) -> None:
    m = monitor(monkeypatch)
    m.handle("key_down", 0x41, tagged=False, now=10.0)
    assert m.user_events == 1 and m.last_user_input == 10.0


def test_escape_twice_within_a_second_stops_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    m = monitor(monkeypatch)
    m.handle("key_down", sub("interrupt").ESC_KEYCODE, tagged=False, now=10.0)
    assert m.killswitch.stopped is False, "one Escape is not a stop"
    m.handle("key_down", sub("interrupt").ESC_KEYCODE, tagged=False, now=10.5)
    assert m.killswitch.stopped is True
    assert m.killswitch.reason == "Esc pressed twice"


def test_escape_twice_a_second_apart_is_not_a_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    m = monitor(monkeypatch)
    m.handle("key_down", sub("interrupt").ESC_KEYCODE, tagged=False, now=10.0)
    m.handle("key_down", sub("interrupt").ESC_KEYCODE, tagged=False, now=12.0)
    assert m.killswitch.stopped is False


def test_a_stop_calls_the_kill_callback_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    m = monitor(monkeypatch)
    m.on_kill = lambda: calls.append("killed")
    m.handle("key_down", sub("interrupt").ESC_KEYCODE, tagged=False, now=10.0)
    m.handle("key_down", sub("interrupt").ESC_KEYCODE, tagged=False, now=10.5)
    assert calls == ["killed"]


def test_idle_time_is_unbounded_before_the_first_event_and_counts_after(monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    m = monitor(monkeypatch)
    assert m.idle_for() == float("inf")
    m.handle("scroll", None, tagged=False, now=time.monotonic())
    assert 0 <= m.idle_for() < 60


def test_the_escape_code_is_the_platform_one() -> None:
    assert sub("interrupt").ESC_KEYCODE == (0x1B if sys.platform == "win32" else 53)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows uses its own hook, tested above")
def test_a_missing_input_permission_is_an_error_not_a_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the framework the monitor says so and keeps running.

    Run on a Mac, the framework is there and the runner reports the permission as
    granted, so the error was None and this asserted nothing. A module set to None in
    sys.modules makes the import fail everywhere, so the sentence is checked on the
    platform whose users actually meet it.
    """
    monkeypatch.setitem(sys.modules, "Quartz", None)
    m = monitor(monkeypatch)
    m._run()
    assert m.error and "Quartz" in m.error
    assert m.killswitch.stopped is False, "no permission is not a reason to stop the agent"


# ------------------------------------------------------------ accessibility


def test_an_element_labels_itself_by_its_best_name(monkeypatch: pytest.MonkeyPatch) -> None:
    ax = sub("ax")
    assert ax.AXElement(role="AXButton", title="Send").label() == "Button 'Send'"
    assert ax.AXElement(role="AXStaticText", description="Hello").label() == "StaticText 'Hello'"
    assert ax.AXElement(role="AXGroup", value="42").label() == "Group '42'"
    assert ax.AXElement().label() == "element ''"


def test_a_long_element_name_is_cut_and_kept_on_one_line(monkeypatch: pytest.MonkeyPatch) -> None:
    ax = sub("ax")
    label = ax.AXElement(role="AXButton", title="a\n" + "b" * 100).label()
    assert "\n" not in label
    assert len(label) < 90


def test_accessibility_without_the_framework_fails_soft(monkeypatch: pytest.MonkeyPatch) -> None:
    """No framework means no elements, no press, and no trusted access - on any host.

    This used to assert that by being run on a machine where pyobjc is absent, which
    meant it never exercised the path it names on the one platform that has the
    framework. A module set to None in sys.modules makes the import fail everywhere,
    so the soft failure is asserted on macOS too - where a Mac user without
    Accessibility permission is exactly who this behaviour is for.
    """
    monkeypatch.setitem(sys.modules, "ApplicationServices", None)
    ax = sub("ax")
    assert ax.element_chain(10.0, 10.0) == []
    assert ax.press(ax.AXElement()) is False
    assert ax.is_trusted() is False
