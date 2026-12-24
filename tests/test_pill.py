"""The listening pill: state, waveform, the living mark, and the window flags."""

from __future__ import annotations

import time

import sys
from typing import Any

import pytest
from PIL import Image

from drishti.engine import plan as plan_module
from drishti.pill import draw, mark, preview, win
from drishti.pill.model import MUTED_TEXT, PillModel, clean_transcript
from drishti.pill.theme import PillTheme


# --- the states ---------------------------------------------------------------


def test_it_starts_on_the_hold_prompt() -> None:
    """At rest the surface says nothing: the eye carries the state, not a row of words."""
    from drishti.pill.eye import state_for

    model = PillModel()
    assert model.phase == "hold"
    assert model.caption_now() == ("", 0.0)
    assert state_for(model) == "idle"


def test_muting_changes_the_words_and_keeps_the_eye_at_rest() -> None:
    from drishti.pill.eye import state_for

    model = PillModel().set_muted(True)
    assert model.headline() == MUTED_TEXT
    assert state_for(model) == "idle"


def test_a_transcript_is_flattened_and_cut() -> None:
    assert clean_transcript("  open\n  chrome  ") == "open chrome"
    long = "word " * 40
    assert len(clean_transcript(long, 40)) == 40
    assert clean_transcript(long, 40).endswith("\u2026")


def test_heard_puts_the_transcript_in_the_headline() -> None:
    model = PillModel().heard("open chrome")
    assert model.phase == "confirm"
    assert model.headline() == "Got it. open chrome"


def test_the_plan_shows_the_running_step_and_counts() -> None:
    model = PillModel().heard("x").plan(["open chrome", "type the search", "press Enter"])
    assert model.phase == "plan"
    assert model.headline() == "open chrome"
    assert model.detail() == "step 1 of 3"
    assert model.shows_task()
    model.step_done(0)
    assert model.headline() == "type the search"
    assert model.detail() == "step 2 of 3"


def test_the_last_step_completes_and_the_pill_says_so() -> None:
    model = PillModel().plan(["one", "two"])
    model.step_done(0)
    model.step_done(1)
    assert model.detail() == "2 of 2 done"
    assert model.headline() == "Done"


def test_stopped_and_failed_carry_the_reason() -> None:
    assert PillModel().stopped("you stopped it").detail() == "you stopped it"
    assert PillModel().failed("model down").headline() == "model down"


# --- the waveform -------------------------------------------------------------


def test_the_waveform_fills_and_scrolls() -> None:
    model = PillModel().listening()
    for level in (0.1, 0.2, 0.3):
        model.level(level)
    assert model.levels[-1] > 0
    assert len(model.levels) == model.bars


def test_silence_falls_to_still() -> None:
    model = PillModel().listening()
    for _ in range(5):
        model.level(0.2)
    assert not model.is_still()
    for _ in range(20):
        model.silent()
    assert model.is_still()


def test_a_quiet_room_reads_as_silence() -> None:
    model = PillModel().listening()
    model.level(0.01)  # below the floor: a hiss, not a voice
    assert model.levels[-1] == 0.0


def test_the_waveform_bar_count_is_fixed() -> None:
    model = PillModel().listening()
    for _ in range(100):
        model.level(0.5)
    assert len(model.levels) == model.bars


# --- the living mark ----------------------------------------------------------


def test_every_pill_phase_maps_onto_his_seven_drawings_one_to_one() -> None:
    """Seven states, seven drawings, and no two pill phases share one.

    The mapping used to collapse eight phases onto five moods of a single ellipse:
    confirm, say and fetch were all "thinking", and hold and stopped were both
    "idle". His drawings are one per state, so the mapping is the identity, and
    `fetch` is the only phase that borrows a drawing because it has none of its
    own - a download is work in flight and shows the arc.
    """
    assert mark.PHASES == ("hold", "listen", "confirm", "say", "plan", "stopped", "error")
    for phase in ("hold", "listen", "confirm", "say", "plan", "stopped", "error"):
        assert mark.mark_from_phase(phase) == phase
    assert mark.mark_from_phase("fetch") == "plan"
    assert mark.mark_from_phase("nothing at all") == "hold"


# --- drawing ------------------------------------------------------------------


def test_the_resting_pill_is_the_eyes_own_box_and_not_a_bar() -> None:
    """At rest the window hugs the eye: a 420-wide strip with an eye in it is a bar."""
    theme = PillTheme()
    image = draw.render(PillModel())
    geometry = draw.panel_geometry(PillModel(), theme)
    assert image.size == (theme.px_rest_width(), int(round(float(geometry["height"]))))
    assert image.width < theme.px_width, "the resting surface is still the full width"
    assert image.mode == "RGBA"


def test_the_surface_has_no_panel_behind_it() -> None:
    """There is no box any more: the eye floats, and the corners are transparent.

    The surface used to be an opaque panel with square corners. Now it is the eye on
    the desktop, so every corner is clear and the only opaque pixels are the eye's.
    """
    image = draw.render(PillModel())
    for corner in (
        (0, 0),
        (image.width - 1, 0),
        (0, image.height - 1),
        (image.width - 1, image.height - 1),
    ):
        assert image.getpixel(corner)[3] == 0, corner


def test_the_plan_pill_is_taller_than_the_others() -> None:
    plan = draw.render(PillModel().plan(["one", "two", "three", "four"]))
    hold = draw.render(PillModel())
    assert plan.height > hold.height


def test_muted_and_unmuted_draw_differently() -> None:
    loud = draw.render(PillModel(), at=1.0)
    muted = draw.render(PillModel().set_muted(True), at=1.0)
    # Two blank surfaces are equal, and on the Windows 3.11 lane at b2fc746 that is what
    # this reported: the assertion failed with both sides all zeros, which says "the two
    # drawings match" about two pictures that drew nothing at all. Say which it is, so the
    # red names its cause instead of hiding it - the same rule as the practice test
    # printing what the child said.
    loud_ink = loud.getchannel("A").getextrema()[1]
    muted_ink = muted.getchannel("A").getextrema()[1]
    assert loud_ink and muted_ink, (
        f"the pill drew nothing: the loud surface is {loud.width}x{loud.height} with a top "
        f"alpha of {loud_ink}, the muted one {muted.width}x{muted.height} with {muted_ink}"
    )
    assert loud.tobytes() != muted.tobytes()
    assert muted.height > loud.height, "mute must add a readable caption, not recolour the eye"


def test_mute_caption_persists_and_does_not_replace_an_active_message() -> None:
    model = PillModel().set_muted(True)
    assert model.caption_now(1.0) == (MUTED_TEXT, 1.0)
    model.said("Just heard that", at=1.0)
    assert model.caption_now(1.0) == ("Just heard that", 1.0)
    assert model.caption_now(100.0) == (MUTED_TEXT, 1.0)
    model.plan(["open Notepad"])
    assert model.caption_now(100.0) == ("", 0.0)
    model.hold(muted=False)
    assert model.caption_now(100.0) == ("", 0.0)


def distinct_or_fail(renders: list[tuple[str, Any]], at: float) -> None:
    """Every state drew its own picture: no two of them match on size and bytes.

    A helper rather than a loop in the test below, so the check can be shown able to
    fail: `test_the_distinctness_check_fails_when_two_states_are_the_same_picture`
    hands it the same picture twice and expects it to raise.
    """
    from itertools import combinations

    for label, image in renders:
        assert image.getchannel("A").getextrema()[1] > 0, f"{label} rendered blank at {at}"
    for (first, a), (second, b) in combinations(renders, 2):
        assert (a.size, a.tobytes()) != (b.size, b.tobytes()), f"{first} and {second} match at {at}"


def test_each_documented_pill_state_and_finished_plan_renders_distinctly_at_the_same_time() -> None:
    from unittest.mock import patch

    from drishti.pill.eye import state_for
    from drishti.pill.model import STATES

    # Fix the state birth time as well as the frame time. Otherwise independent
    # iris seeds can make two identical semantic states look different by chance.
    with patch("time.monotonic", return_value=100.0):
        models = [(row.name, row.model(at=100.0)) for row in STATES]
        models.append(("Finished plan", PillModel().plan(["open Notepad"]).step_done(0)))
    assert {state_for(model) for _, model in models} == {
        "idle", "listening", "thinking", "acting", "approval", "done", "error"
    }
    for at in (100.0, 100.25, 101.0):
        distinct_or_fail([(label, draw.render(model, at=at)) for label, model in models], at)



def test_the_distinctness_check_fails_when_two_states_are_the_same_picture() -> None:
    """THE NEGATIVE CONTROL for the test above.

    A distinctness assertion that has never been seen to fail is a fence that greps a
    string instead of running the code. The same picture goes in twice under two names,
    which cannot differ by chance the way two iris seeds can, and the check must say so.
    """
    image = draw.render(PillModel(), at=100.0)
    with pytest.raises(AssertionError, match="match at 100.0"):
        distinct_or_fail([("hold", image), ("listen", image)], 100.0)


def test_a_still_waveform_and_a_live_one_draw_differently() -> None:
    still = PillModel().listening()
    live = PillModel().listening()
    for level in (0.2, 0.3, 0.1, 0.25):
        live.level(level)
    assert draw.render(still).tobytes() != draw.render(live).tobytes()


def test_every_state_renders_without_error() -> None:
    states = [
        PillModel(),
        PillModel().set_muted(True),
        PillModel().listening(),
        PillModel().heard("open chrome"),
        PillModel().plan(["one", "two"]),
        PillModel().stopped("you stopped it"),
        PillModel().failed("model down"),
    ]
    theme = PillTheme()
    for model in states:
        image = draw.render(model, at=1.0)
        geometry = draw.panel_geometry(model, theme, 1.0)
        assert image.size[0] == int(round(float(geometry["width"]))), model.phase
        assert image.size[0] <= theme.px_width


def test_a_long_transcript_is_cut_to_fit_the_pill() -> None:
    model = PillModel().heard("word " * 40)
    image = draw.render(model)
    assert image.size[0] == PillTheme().px_width


# --- the window ---------------------------------------------------------------


def test_the_style_flags_are_the_four_promises() -> None:
    style = win.PillWindow().style()
    for flag in (win.WS_EX_LAYERED, win.WS_EX_TRANSPARENT, win.WS_EX_NOACTIVATE, win.WS_EX_TOPMOST):
        assert style & flag


def test_the_panel_sits_top_centre() -> None:
    """Centred, and `margin_top` below the top of the area it may use.

    The work area is supplied, not read from the machine: a test that asks the
    real desktop where its taskbar is passes on Linux (no work area at all) and
    fails on a Windows runner (one with a taskbar), which is a test of the box,
    not of the placement.
    """
    theme = PillTheme()
    window = win.PillWindow(theme, dlls=fake_loader(*with_work_area(0, 0, 1920, 1080)))
    x, y = window.position(1920, 1080)
    assert x == (1920 - theme.px_width) // 2
    assert y == theme.margin_top


def test_the_placed_pill_is_inside_the_work_area_in_every_state() -> None:
    """The tallest state must fit, not just the waiting one.

    A pill placed for 64px while painting 188px puts its bottom edge on the
    taskbar - which is what a real capture showed. The tallest state a plan can
    reach is every row plus the queue line, and that is the one asserted.
    """
    theme = PillTheme()
    work = (0, 0, 1366, 720)
    window = win.PillWindow(theme, dlls=fake_loader(*with_work_area(*work)))
    tallest = theme.height_for(
        PillModel().plan([f"step {index}" for index in range(plan_module.MAX_STEPS)], queue=["one", "two"])
    )
    assert tallest > theme.px_height  # the state that broke it
    for height in (theme.px_height, tallest):
        _, y = window.position(1366, 768, height=height)
        assert y >= work[1], f"top edge above the work area for {height}px"
        assert y + height <= work[3], f"bottom edge below the work area for {height}px"
    # And the top edge keeps its margin rather than sitting on the edge itself.
    _, y = window.position(1366, 768, height=tallest)
    assert y == work[1] + theme.margin_top


def test_a_taller_pill_is_painted_where_it_fits() -> None:
    """The window is placed from the image it is about to paint, not the base size."""
    theme = PillTheme()
    model = PillModel().plan(["open Chrome", "search flights"], queue=["type hello", "open Calculator"])
    tallest = theme.height_for(model)
    user32, gdi32 = with_work_area(0, 0, 1366, 720)
    user32.GetSystemMetrics = lambda index: (1366, 768)[index]  # type: ignore[method-assign]
    window = win.PillWindow(theme, dlls=fake_loader(user32, gdi32))
    window.open()
    window.show(draw.render(model))
    assert user32.update_args is not None
    painted = user32.update_args[3].contents
    placed = user32.update_args[2].contents
    assert painted.cy == tallest
    assert placed.y == window.position(1366, 768, height=tallest)[1]
    assert placed.y + painted.cy <= 720


def test_premultiplied_bgra_is_what_the_layered_window_needs() -> None:
    image = Image.new("RGBA", (1, 1), (200, 100, 50, 255))
    assert win.to_premultiplied_bgra(image) == bytes((50, 100, 200, 255))
    half = Image.new("RGBA", (1, 1), (200, 100, 50, 128))
    b, g, r, a = win.to_premultiplied_bgra(half)
    assert a == 128
    assert (b, g, r) == (int(50 * 128 / 255), int(100 * 128 / 255), int(200 * 128 / 255))


class FakeUser32:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.affinity: list[int] = []
        self.affinity_ok = 1
        self.update_args: tuple[Any, ...] | None = None
        self.window_size: tuple[int, int] | None = None
        self.registered_classes: list[Any] = []
        self.unregistered_classes: list[str] = []

    def _record(self, name: str, *args: Any) -> None:
        self.calls.append((name, args))

    def GetModuleHandleW(self, name: Any) -> int:
        return 0

    def RegisterClassW(self, wc: Any) -> int:
        self._record("RegisterClassW", wc)
        self.registered_classes.append(wc.contents)
        return 1

    def UnregisterClassW(self, name: str, hinstance: Any) -> int:
        self._record("UnregisterClassW", name, hinstance)
        self.unregistered_classes.append(name)
        return 1

    def CreateWindowExW(self, *args: Any) -> int:
        self._record("CreateWindowExW", *args)
        return 4242

    def SetWindowDisplayAffinity(self, hwnd: int, affinity: int) -> int:
        self.affinity.append(affinity)
        return self.affinity_ok if affinity == win.WDA_EXCLUDEFROMCAPTURE else 1

    def ShowWindow(self, hwnd: int, cmd: int) -> int:
        self._record("ShowWindow", cmd)
        return 1

    def SetWindowPos(self, hwnd: int, after: int, x: int, y: int, cx: int, cy: int, flags: int) -> int:
        self._record("SetWindowPos", after, flags)
        self.window_size = (cx, cy)
        return 1

    def DefWindowProcW(self, hwnd: Any, msg: Any, wparam: Any, lparam: Any) -> int:
        return 0

    def GetDC(self, hwnd: Any) -> int:
        return 11

    def ReleaseDC(self, hwnd: Any, dc: Any) -> int:
        return 1

    def GetSystemMetrics(self, index: int) -> int:
        return 1920 if index == 0 else 1080

    def UpdateLayeredWindow(self, *args: Any) -> int:
        self.update_args = args
        self._record("UpdateLayeredWindow")
        return 1

    def DestroyWindow(self, hwnd: int) -> int:
        self._record("DestroyWindow")
        return 1

    def SetForegroundWindow(self, hwnd: int) -> int:  # must never be called
        self._record("SetForegroundWindow")
        return 1


class FakeGdi32:
    def CreateCompatibleDC(self, source: Any) -> int:
        return 21

    def CreateDIBSection(self, *args: Any) -> int:
        return 31

    def SelectObject(self, dc: int, obj: int) -> int:
        return 1

    def SetBitmapBits(self, bitmap: int, count: int, bits: bytes) -> int:
        return count

    def DeleteObject(self, obj: int) -> int:
        return 1

    def DeleteDC(self, dc: int) -> int:
        return 1


def fake_loader(user32: FakeUser32, gdi32: FakeGdi32) -> Any:
    table = {"user32": user32, "kernel32": user32, "gdi32": gdi32}

    def load(name: str) -> Any:
        return table[name]

    return load


def test_opening_and_painting_never_takes_focus_and_never_gets_captured() -> None:
    user32, gdi32 = FakeUser32(), FakeGdi32()
    window = win.PillWindow(dlls=fake_loader(user32, gdi32))
    window.open()
    window.show(draw.render(PillModel()))
    window.close()

    names = [name for name, _ in user32.calls]
    assert "SetForegroundWindow" not in names
    assert ("ShowWindow", (win.SW_SHOWNOACTIVATE,)) in user32.calls
    assert ("SetWindowPos", (win.HWND_TOPMOST, win.SWP_NOACTIVATE | win.SWP_SHOWWINDOW)) in user32.calls
    assert user32.affinity[0] == win.WDA_EXCLUDEFROMCAPTURE
    assert "UpdateLayeredWindow" in names
    assert "DestroyWindow" in names


def test_the_exclusion_falls_back_on_an_older_windows() -> None:
    user32, gdi32 = FakeUser32(), FakeGdi32()
    user32.affinity_ok = 0
    window = win.PillWindow(dlls=fake_loader(user32, gdi32))
    window.open()
    assert user32.affinity == [win.WDA_EXCLUDEFROMCAPTURE, win.WDA_MONITOR]
    assert "exclude:1" in window.calls


def test_a_machine_that_cannot_open_a_window_gets_none_not_an_exception() -> None:
    assert win.open_pill() is None if sys.platform != "win32" else True


def test_showing_before_opening_is_an_error() -> None:
    with pytest.raises(win.WindowUnavailable):
        win.PillWindow().show(draw.render(PillModel()))


# --- the preview --------------------------------------------------------------


def test_the_preview_is_written_and_is_the_widgets_own_rendering(tmp_path: Any) -> None:
    path = preview.write_preview(tmp_path / "preview.png")
    image = Image.open(path)
    assert image.size == preview.CANVAS
    assert image.mode == "RGB"


def test_the_preview_shows_every_state() -> None:
    captions = [caption for caption, _, _ in preview.state_models()]
    assert len(captions) == 7
    assert captions[0].startswith("1") and captions[-1].startswith("7")
    assert any("rest" in caption.lower() for caption in captions)
    assert any("failed" in caption.lower() for caption in captions)


# --- the brand palette --------------------------------------------------------


def test_every_colour_the_widget_draws_comes_from_the_brand_palette() -> None:
    """The check that stops a colour being picked by eye and drifting."""
    import dataclasses

    from drishti.pill import palette

    allowed = palette.palette_rgbs() | {palette.SHADOW}
    theme = PillTheme()
    for field_info in dataclasses.fields(PillTheme):
        value = getattr(theme, field_info.name)
        if isinstance(value, tuple) and len(value) in (3, 4) and all(isinstance(v, int) for v in value):
            assert tuple(value[:3]) in allowed, f"{field_info.name} is {value[:3]}, which is not in the palette"


def test_the_preview_uses_only_the_brand_palette_too() -> None:
    from drishti.pill import palette, preview

    allowed = palette.palette_rgbs() | {palette.SHADOW}
    for name in ("BACKGROUND_TOP", "BACKGROUND_BOTTOM", "CAPTION", "TITLE", "NOTE", "ACCENT"):
        value = getattr(preview, name)
        assert tuple(value[:3]) in allowed, f"{name} is {value[:3]}, which is not in the palette"


def test_the_palette_is_exactly_the_five_brand_colours() -> None:
    from drishti.pill import palette

    assert palette.PALETTE == {
        "ink": "#1D1B19",
        "cream": "#FBF1DE",
        "marigold": "#E9A13B",
        "kumkum": "#C2402E",
        "leaf": "#1E5B45",
    }


def test_colours_that_carry_information_are_legible_on_the_pill() -> None:
    from drishti.pill import palette

    ink = palette.rgb(palette.INK)
    theme = PillTheme()
    for name in ("text", "confirm", "step_done", "step_running", "camera_colour"):
        ratio = palette.contrast(getattr(theme, name)[:3], ink)
        assert ratio >= 3.0, f"{name} is {ratio:.2f}:1 against the pill"


def test_listening_is_marigold_because_leaf_is_too_dark_on_ink() -> None:
    """The ring that means "it is hearing you" is the one colour that reads on any ground."""
    from drishti.pill import palette

    ink = palette.rgb(palette.INK)
    assert palette.contrast(palette.rgb(palette.LEAF), ink) < 3.0
    assert palette.contrast(palette.rgb(palette.MARIGOLD), ink) >= 7.0
    from drishti.pill.eye import pose

    model = PillModel().listening()
    assert pose(model, time.monotonic()).ring_colour[:3] == palette.rgb(palette.MARIGOLD)


def test_error_is_kumkum_and_waiting_is_a_deeper_amber() -> None:
    """The two rings a person must not confuse: something failed, or something waits."""
    from drishti.pill import palette
    from drishti.pill.eye import pose

    now = time.monotonic()
    assert pose(PillModel().failed("it broke"), now).ring_colour[:3] == palette.rgb(palette.KUMKUM)
    waiting = pose(PillModel().ask("Run this?", now + 20), now).ring_colour[:3]
    assert waiting == palette.rgb(PillTheme().eye_approval_colour)
    assert waiting != palette.rgb(palette.MARIGOLD)


def test_the_error_reason_appears_exactly_once() -> None:
    """A failure that says the same sentence twice looks like a rendering bug.

    The headline carries the reason; the detail line is for something else, and when
    there is nothing else it is empty.
    """
    from drishti.pill.model import PillModel

    pill = PillModel().failed("the browser would not start")
    lines = [pill.headline(), pill.detail()]
    assert sum(line.count("the browser would not start") for line in lines) == 1
    assert lines[0] == "the browser would not start"
    assert lines[1] == ""


def test_a_stopped_pill_still_says_why_below_its_headline() -> None:
    from drishti.pill.model import PillModel

    pill = PillModel().stopped("the user pressed stop")
    assert pill.headline() == "Stopped"
    assert pill.detail() == "the user pressed stop"


class _Proc:
    """A window procedure with ctypes metadata, the way the real one has it."""

    def __init__(self) -> None:
        self.argtypes: Any = None
        self.restype: Any = None
        self.called: tuple[Any, ...] | None = None

    def __call__(self, *args: Any) -> int:
        self.called = args
        return 7


def test_the_window_procedure_handles_a_64_bit_message_value() -> None:
    """Windows sends 64-bit values in lparam; without argtypes ctypes overflows.

    That overflow happens inside the window procedure, so the window opens and
    never paints: it looks like a rendering bug and is a calling-convention one.
    """
    import ctypes

    user32, gdi32 = FakeUser32(), FakeGdi32()
    proc = _Proc()
    user32.DefWindowProcW = proc  # type: ignore[method-assign]
    window = win.PillWindow(dlls=fake_loader(user32, gdi32))
    big = (1 << 40) + 12345
    assert window._default_proc(None, 0x000F, 0, big) == 7
    assert proc.argtypes == [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
    assert proc.restype is ctypes.c_void_p
    assert proc.called is not None and proc.called[3] == big


def with_work_area(left: int, top: int, right: int, bottom: int, *, answer: int = 1) -> tuple[FakeUser32, FakeGdi32]:
    """A user32 whose SystemParametersInfoW reports this work area.

    `answer=0` is Windows refusing the question, which must fall back to the
    screen edge rather than leaving the pill wherever it was.
    """
    import ctypes

    from ctypes import wintypes

    user32, gdi32 = FakeUser32(), FakeGdi32()

    def SystemParametersInfoW(action: int, param: int, ptr: Any, winini: int) -> int:
        rect = ctypes.cast(ptr, ctypes.POINTER(wintypes.RECT)).contents
        rect.left, rect.top, rect.right, rect.bottom = left, top, right, bottom
        return answer

    user32.SystemParametersInfoW = SystemParametersInfoW  # type: ignore[method-assign]
    return user32, gdi32


def test_the_panel_sits_below_a_top_taskbar_not_under_it() -> None:
    """The top margin is measured from the work area, not the screen edge.

    Windows counts the taskbar as part of the screen, so a panel placed 24px below
    the screen's top edge sits under a taskbar that runs along the top of it.
    """
    theme = win.PillTheme()
    window = win.PillWindow(theme, dlls=fake_loader(*with_work_area(0, 40, 1920, 1080)))
    _, y = window.position(1920, 1080)
    assert y == 40 + theme.margin_top
    assert y > theme.margin_top


def test_without_a_work_area_it_falls_back_to_the_screen_edge() -> None:
    """No work area means the screen's own bottom edge, and both ways of not having one.

    Windows can refuse the question (0) or not answer it at all (the call is not
    there); a pill that landed on the taskbar in either case would be worse than
    one placed from the screen edge.
    """
    theme = win.PillTheme()
    refused = win.PillWindow(theme, dlls=fake_loader(*with_work_area(0, 0, 1920, 1032, answer=0)))
    _, y = refused.position(1920, 1080)
    assert y == theme.margin_top

    def raises(action: int, param: int, ptr: Any, winini: int) -> int:
        raise OSError("no SystemParametersInfoW on this DLL")

    silent_user32, silent_gdi32 = FakeUser32(), FakeGdi32()
    silent_user32.SystemParametersInfoW = raises  # type: ignore[method-assign]
    silent = win.PillWindow(theme, dlls=fake_loader(silent_user32, silent_gdi32))
    _, y = silent.position(1920, 1080)
    assert y == theme.margin_top


def test_the_pill_grows_one_row_when_something_is_queued_behind_the_plan() -> None:
    """Several instructions at once must be visible, or the queue looks dropped."""
    from drishti.pill.draw import render
    from drishti.pill.model import PillModel

    theme = win.PillTheme()
    plan = PillModel().plan(["open Chrome", "search flights"])
    queued = PillModel().plan(["open Chrome", "search flights"], queue=["type hello", "open Calculator"])
    assert theme.height_for(queued) == theme.height_for(plan) + 22
    assert render(queued).size[1] == render(plan).size[1] + int(round(22 * theme.scale))


def test_a_plan_with_nothing_queued_draws_no_queue_line() -> None:
    from drishti.pill.draw import render
    from drishti.pill.model import PillModel

    plain = render(PillModel().plan(["open Chrome"]))
    assert plain.size[1] == render(PillModel().plan(["open Chrome"], queue=[])).size[1]


def test_the_window_is_sized_to_the_picture_before_the_picture_is_painted() -> None:
    """A layered window is clipped to its own rect, so the rect has to grow first.

    The panel is 159 tall at rest and 392 with a plan and its queue. The window was
    created at the resting height and UpdateLayeredWindow only defines the surface,
    so the real capture of a running plan came out with its last step rows cut off
    at the window's edge. The resize happens in the same paint call, before it.
    """
    from drishti.pill.model import PillModel

    user32, gdi32 = FakeUser32(), FakeGdi32()
    window = win.PillWindow(dlls=fake_loader(user32, gdi32))
    window.open()
    assert user32.window_size == (window.theme.px_width, window.theme.px_height)

    plan = PillModel().heard("search the timetable").plan(["open Chrome", "type the search", "press Enter"])
    plan.queue = ["open the calendar"]
    frame = draw.render(plan)
    assert frame.height > window.theme.px_height, "this plan is taller than the resting panel"
    window.show(frame)

    assert user32.window_size == frame.size
    assert window.calls.index("resize") < window.calls.index("paint")
    # The paint itself is the size of the window, in the same frame.
    size = user32.update_args[3].contents
    assert (size.cx, size.cy) == frame.size


def test_the_window_height_is_the_layout_height_and_not_a_guess() -> None:
    from drishti.pill.model import PillModel

    user32, gdi32 = FakeUser32(), FakeGdi32()
    window = win.PillWindow(dlls=fake_loader(user32, gdi32))
    window.open()
    plan = PillModel().heard("search the timetable").plan(["open Chrome", "type the search", "press Enter"])
    plan.queue = ["open the calendar"]
    assert window.theme.height_for(plan) == draw.render(plan).height
    window.show(draw.render(plan))
    assert user32.window_size == (window.theme.px_width, window.theme.height_for(plan))


def test_two_windows_never_share_a_window_class() -> None:
    """The class name decides which window procedure native code calls.

    It used to be built from `id(self)`. CPython reuses an id once the object that held it
    is freed, so a second window could be handed the first one's class name - and with it a
    registration whose window procedure had already been freed along with that object. The
    next message to that window is then a call into freed memory: an access violation, on
    the message pump's thread, where no `except` can see it.
    """
    user32, gdi32 = FakeUser32(), FakeGdi32()
    first = win.PillWindow(dlls=fake_loader(user32, gdi32))
    first.open()
    second = win.PillWindow(dlls=fake_loader(user32, gdi32))
    second.open()

    assert first._class_name != second._class_name
    assert [wc.lpszClassName for wc in user32.registered_classes] == [first._class_name, second._class_name]
    assert f"{id(second):x}" not in second._class_name, "the name is an id again, so it can be reused"


def test_closing_a_window_unregisters_its_class_and_lets_go_of_the_procedure() -> None:
    """A class left registered keeps the address of a procedure that has gone."""
    user32, gdi32 = FakeUser32(), FakeGdi32()
    window = win.PillWindow(dlls=fake_loader(user32, gdi32))
    window.open()
    name = window._class_name
    assert name in win._LIVE_PROCS

    window.close()

    assert user32.unregistered_classes == [name]
    assert name not in win._LIVE_PROCS


def test_a_class_name_is_never_handed_to_a_later_window() -> None:
    import gc

    user32, gdi32 = FakeUser32(), FakeGdi32()
    first = win.PillWindow(dlls=fake_loader(user32, gdi32))
    first.open()
    name = first._class_name
    first.close()
    del first
    gc.collect()

    later = win.PillWindow(dlls=fake_loader(user32, gdi32))
    later.open()

    assert later._class_name != name
    assert user32.unregistered_classes == [name]
