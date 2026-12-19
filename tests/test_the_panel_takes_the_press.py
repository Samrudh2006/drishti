"""The panel takes the press, and a press on a row does what the row says.

He installed v0.1.4, saw the panel, and said it looked like a static image. Two window
styles made it one: `WS_EX_TRANSPARENT`, which sends every click to the desktop behind the
window, and `WS_EX_NOACTIVATE` with `MA_NOACTIVATE`, which means the window can never take
the keyboard even if a click did land. Both were right when the pill was only a status
line. The pill is now the way into the product, so both are wrong.

What these hold:

* the panel's window style is not click-through and can take the keyboard; a display-only
  window still has both flags, because that behaviour is still wanted somewhere;
* a press activates the window before it reports what was hit, so the keyboard follows the
  click;
* the hit test answers from the geometry that was drawn: the gear, each of the three mode
  tabs, the voice row, and nothing for a point outside the panel;
* the gear opens setup and a mode tab asks for that mode, through the indicator that owns
  the panel.
"""

from __future__ import annotations

import time

from typing import Any

from drishti.indicator import PillIndicator
from drishti.pill import draw, hit
from drishti.pill.model import PillModel
from drishti.pill.theme import PillTheme
from drishti.pill.win import (
    MA_ACTIVATE,
    WM_LBUTTONDOWN,
    WM_MOUSEACTIVATE,
    PillWindow,
    WS_EX_NOACTIVATE,
    WS_EX_TRANSPARENT,
)


class Dll:
    """The one call the window makes when it is pressed."""

    def __init__(self) -> None:
        self.foreground: list[int] = []
        self.focused: list[int] = []

    def SetForegroundWindow(self, hwnd: Any) -> int:
        self.foreground.append(int(hwnd))
        return 1

    def SetFocus(self, hwnd: Any) -> int:
        self.focused.append(int(hwnd))
        return 1

    def DefWindowProcW(self, *args: Any) -> int:
        return 0


def _window(**kwargs: Any) -> tuple[PillWindow, Dll]:
    dll = Dll()
    window = PillWindow(PillTheme(), dlls=lambda name: dll, **kwargs)
    window._hwnd = 1234
    return window, dll


def _geometry(model: PillModel | None = None, theme: PillTheme | None = None) -> tuple[dict[str, Any], PillTheme]:
    theme = theme or PillTheme()
    model = model or PillModel()
    return draw.panel_geometry(model, theme), theme


def test_the_panel_is_not_click_through_and_can_take_the_keyboard() -> None:
    panel, _ = _window(interactive=True)
    style = panel.style()
    assert style & WS_EX_TRANSPARENT == 0, "the panel is still click-through"
    assert style & WS_EX_NOACTIVATE == 0, "the panel still cannot be activated"


def test_a_display_only_window_keeps_both_flags() -> None:
    """The behaviour is still right for a surface that only shows state."""
    passive, _ = _window(interactive=False)
    style = passive.style()
    assert style & WS_EX_TRANSPARENT == WS_EX_TRANSPARENT
    assert style & WS_EX_NOACTIVATE == WS_EX_NOACTIVATE


def test_the_panel_activates_when_it_is_pressed() -> None:
    panel, _ = _window(interactive=True)
    answer = panel._default_proc(1234, WM_MOUSEACTIVATE, 0, 0)
    assert answer == MA_ACTIVATE, "the panel still refuses activation, so the keyboard goes elsewhere"


def test_a_display_only_window_leaves_activation_to_its_flag() -> None:
    """It never asks for activation: `WS_EX_NOACTIVATE` is what refuses it, and the
    window procedure has nothing to answer for a message it does not handle."""
    passive, _ = _window(interactive=False)
    assert passive._default_proc(1234, WM_MOUSEACTIVATE, 0, 0) == 0
    assert passive.style() & WS_EX_NOACTIVATE


def test_a_press_brings_the_panel_forward_before_it_reports() -> None:
    """A press on an answer activates the window and then reports the answer."""
    from drishti.pill.model import PillModel

    panel, dll = _window(interactive=True)
    seen: list[str] = []
    panel.on_click = seen.append
    model = PillModel().ask("Run this? open chrome", time.monotonic() + 20)
    panel._geometry, theme = _geometry(model)
    panel.theme = theme

    box = panel._geometry["decision"]
    x = int((box[0] + box[2]) / 2)
    y = int((box[1] + box[3]) / 2)
    panel._default_proc(1234, WM_LBUTTONDOWN, 0, (y << 16) | (x & 0xFFFF))
    panel.deliver()

    assert dll.foreground == [1234] and dll.focused == [1234], "the press did not activate the window"
    assert seen == [hit.YES], f"the press on Yes reported {seen}"


def test_the_hit_test_answers_from_the_boxes_that_were_painted() -> None:
    """Yes and No answer where they are drawn, the eye is the handle, and the rest is nothing."""
    from drishti.pill.model import PillModel

    model = PillModel().ask("Run this? open chrome", time.monotonic() + 20)
    geometry, theme = _geometry(model)
    for approved, name in ((True, hit.YES), (False, hit.NO)):
        box = geometry["decision"] if approved else geometry["decision_no"]
        assert hit.hit_test(geometry, theme, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2) == name
    eye = geometry["eye"]
    assert hit.hit_test(geometry, theme, (eye[0] + eye[2]) / 2, (eye[1] + eye[3]) / 2) == hit.EYE, (
        "the eye is the handle that moves the surface"
    )
    assert hit.hit_test(geometry, theme, 1, 1) == hit.NOTHING, "a point outside the surface hit something"

    resting, _ = _geometry(PillModel())
    resting_eye = resting["eye"]
    assert hit.hit_test(
        resting, theme, (resting_eye[0] + resting_eye[2]) / 2, (resting_eye[1] + resting_eye[3]) / 2
    ) == (hit.EYE), "the resting eye is the handle, and the only thing on a resting surface"
    assert hit.hit_test(resting, theme, resting_eye[2] + 4, resting_eye[1] + 4) == hit.NOTHING, (
        "the margin around the resting eye is not a handle"
    )


def test_the_answers_report_through_the_indicator_when_it_asks() -> None:
    from drishti.pill import hit

    answered: list[bool] = []
    panel = PillIndicator()
    panel._on_answer = answered.append
    panel._clicked(hit.YES)
    panel._clicked(hit.NO)
    panel._clicked(hit.NOTHING)
    assert answered == [True, False]


def test_the_mode_word_is_a_target_and_a_resting_surface_has_none() -> None:
    """The mode is shown on the card, so the mode has to be changeable from it.

    A surface that says "Dry run" and cannot leave it is worse than one with a
    button that does nothing: Dry run plans and Drive acts on the machine. The word
    is the target, and it exists only while the card does.
    """
    from drishti.pill import hit
    from drishti.pill.model import PillModel

    model = PillModel().plan(["open Chrome"]).set_mode("dry-run")
    geometry, theme = _geometry(model)
    box = geometry["mode_box"]
    assert hit.hit_test(geometry, theme, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2) == hit.MODE

    resting, _ = _geometry(PillModel())
    assert "mode_box" not in resting, "a resting surface offered a mode to press"


def test_a_press_on_the_mode_word_asks_for_the_next_one() -> None:
    from drishti.indicator import PillIndicator
    from drishti.pill import hit

    asked: list[str] = []
    panel = PillIndicator()
    panel.route(on_mode=asked.append)
    panel.set_mode("dry-run")
    panel._clicked(hit.MODE)
    assert asked == ["background"], f"the mode word asked for {asked}"

    panel.set_mode("drive")
    panel._clicked(hit.MODE)
    assert asked == ["background", "dry-run"], "the last mode did not come round to the first"
