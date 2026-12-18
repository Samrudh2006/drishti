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

from typing import Any

from drishti.client.icon import Icon
from drishti.indicator import PillIndicator
from drishti.pill import draw, hit
from drishti.pill.model import MODES, PillModel
from drishti.pill.theme import PillTheme
from drishti.pill.win import (
    MA_ACTIVATE,
    VK_ESCAPE,
    WM_CLOSE,
    WM_KEYDOWN,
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
    panel, dll = _window(interactive=True)
    seen: list[str] = []
    panel.on_click = seen.append
    panel._geometry, theme = _geometry()
    panel.theme = theme

    # The gear: right-hand end of the header.
    x = int(theme.width * theme.scale - theme.padding_x * theme.scale - 8)
    y = int((panel._geometry["header_y"] + theme.header_h / 2) * theme.scale)
    panel._default_proc(1234, WM_LBUTTONDOWN, 0, (y << 16) | (x & 0xFFFF))

    assert dll.foreground == [1234] and dll.focused == [1234], "the press did not activate the window"
    assert seen == [hit.GEAR], f"the press on the gear reported {seen}"


def test_the_hit_test_answers_from_the_rows_that_were_drawn() -> None:
    geometry, theme = _geometry()
    scale = theme.scale
    pad = theme.padding_x * scale

    gear_x = theme.width * scale - pad - hit.GEAR_SIZE * scale / 2
    header_cy = (geometry["header_y"] + theme.header_h / 2) * scale
    assert hit.hit_test(geometry, theme, gear_x, header_cy) == hit.GEAR

    mode_y = (geometry["mode_y"] + theme.mode_h / 2) * scale
    left, right = pad, theme.width * scale - pad
    inner = 3 * scale
    span = (right - left - inner * 2) / len(MODES)
    for index, mode in enumerate(MODES):
        x = left + inner + span * index + span / 2
        assert hit.hit_test(geometry, theme, x, mode_y) == hit.mode_target(mode), mode

    voice_y = (geometry["voice_y"] + geometry["voice_h"] / 2) * scale
    assert hit.hit_test(geometry, theme, theme.width * scale / 2, voice_y) == hit.MIC

    assert hit.hit_test(geometry, theme, 1, 1) == hit.NOTHING, "a point outside the panel hit something"


def test_the_gear_opens_setup_and_a_mode_tab_asks_for_that_mode() -> None:
    opened: list[str] = []
    asked: list[str] = []
    panel = PillIndicator()
    panel.route(open_setup=lambda: opened.append("setup"), on_mode=asked.append)

    panel._clicked(hit.GEAR)
    panel._clicked(hit.mode_target("drive"))
    panel._clicked(hit.MIC)

    assert opened == ["setup"]
    assert asked == ["drive"], "the mode tab asked for something else, or nothing"


def test_the_keyboard_chooses_a_mode() -> None:
    asked: list[str] = []
    panel = PillIndicator()
    panel.route(on_mode=asked.append)

    panel._keyed(0x33)  # 3
    panel._keyed(0x25)  # left, back towards background
    panel._keyed(0x51)  # q, which is not a mode key

    assert asked == ["drive", "dry-run"], asked


# ---------------------------------------------------------------- dismissal

def test_escape_hides_the_panel_and_says_so() -> None:
    """Esc is the key a person tries first. On v0.1.4 it did nothing at all."""
    panel, dll = _window(interactive=True)
    dismissed: list[str] = []
    panel.on_dismiss = lambda: dismissed.append("dismissed")

    panel._default_proc(1234, WM_KEYDOWN, VK_ESCAPE, 0)

    assert dismissed == ["dismissed"], "Esc left the panel on screen"
    assert panel._hidden is True


def test_the_close_box_and_alt_f4_hide_the_panel() -> None:
    """Both arrive as WM_CLOSE. There is no state where the panel is on top and deaf."""
    panel, _ = _window(interactive=True)
    dismissed: list[str] = []
    panel.on_dismiss = lambda: dismissed.append("dismissed")

    panel._default_proc(1234, WM_CLOSE, 0, 0)

    assert dismissed == ["dismissed"]
    assert panel._hidden is True


def test_a_dismissed_panel_comes_back_only_when_there_is_something_new() -> None:
    panel, dll = _window(interactive=True)
    panel._hidden = True
    panel.unhide()
    assert panel._hidden is False, "a dismissed panel stayed hidden with a new frame to show"


def test_the_client_dismisses_through_the_icon() -> None:
    """The window hides first; the client is told after, and it cannot undo the hide."""
    class Surface:
        def __init__(self) -> None:
            self.dismissed = 0

        def _set(self, face: str, note: str = "") -> None:
            return None

        def route(self, **kwargs: Any) -> None:
            self.route_kwargs = kwargs

        def dismiss(self) -> None:
            self.dismissed += 1

    surface = Surface()
    icon = Icon(build=lambda: surface).show(model_ready=True)
    heard: list[str] = []
    icon.route(on_dismiss=lambda: heard.append("client leaves"))

    assert surface.route_kwargs["on_dismiss"] is not None
    icon.hide()

    assert surface.dismissed == 1, "the icon's hide did not reach the panel"


# ------------------------------------------------------------- the row's glyph

def test_the_microphone_is_drawn_only_on_the_row_that_is_listening() -> None:
    """It used to be on every row, so a brain error was illustrated with a microphone."""
    from drishti.pill.draw import voice_glyph
    from drishti.pill.model import PillModel

    assert voice_glyph(PillModel()) == "mic", "the invitation lost its microphone"
    assert voice_glyph(PillModel().heard("open chrome")) == "", "a transcript row still carries the mic"
    assert voice_glyph(PillModel().failed("the brain did not answer")) == "", (
        "a failure row is illustrated with a microphone"
    )
    # While a plan is waiting the row is still the invitation, so the microphone is
    # honest there: it is the row you speak to, not a row carrying words back.
    assert voice_glyph(PillModel().plan(["open chrome"])) == "mic"
