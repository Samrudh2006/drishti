"""The indicator must not swallow clicks and must not appear in the frame."""

from __future__ import annotations

import ctypes
import sys

import pytest

from drishti.client import overlay

WINDOWS = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")


def test_the_style_includes_every_bit_it_needs() -> None:
    style = overlay.overlay_style(0)
    assert overlay.has_overlay_style(style)
    assert style & overlay.WS_EX_LAYERED
    assert style & overlay.WS_EX_TRANSPARENT
    assert style & overlay.WS_EX_NOACTIVATE
    assert style & overlay.WS_EX_TOOLWINDOW


def test_existing_style_bits_are_kept() -> None:
    assert overlay.overlay_style(0x00000010) & 0x00000010


def test_a_plain_window_is_not_an_overlay() -> None:
    assert overlay.has_overlay_style(0) is False
    assert overlay.has_overlay_style(overlay.WS_EX_LAYERED) is False


def test_capture_exclusion_is_the_strong_value() -> None:
    # WDA_MONITOR (1) blanks the window instead of removing it; 0x11 is the one that works.
    assert overlay.WDA_EXCLUDEFROMCAPTURE == 0x11
    assert overlay.WDA_EXCLUDEFROMCAPTURE != overlay.WDA_MONITOR


def test_off_windows_it_refuses_instead_of_pretending() -> None:
    if sys.platform == "win32":
        pytest.skip("this is the Windows path")
    with pytest.raises(OSError):
        overlay.apply(1234)
    assert overlay.prepare_tk_window(object()) is None


@pytest.mark.windows
@WINDOWS
def test_a_real_window_becomes_click_through_and_uncapturable() -> None:
    import tkinter as tk

    root = tk.Tk()
    try:
        applied = overlay.prepare_tk_window(root)
        assert applied is not None
        assert applied.click_through is True
        assert applied.excluded is True
    finally:
        root.destroy()


class _FakeUser32:
    """Just enough user32 to watch the affinity a window ends up with."""

    def __init__(self) -> None:
        self.style = 0
        self.affinity = 0
        self.calls: list[int] = []

    def GetWindowLongW(self, _hwnd: int, _index: int) -> int:
        return self.style

    def SetWindowLongW(self, _hwnd: int, _index: int, style: int) -> int:
        self.style = style
        return style

    def SetWindowDisplayAffinity(self, _hwnd: int, affinity: int) -> int:
        self.affinity = affinity
        self.calls.append(affinity)
        return 1


class _FakeWindll:
    def __init__(self, user32: _FakeUser32) -> None:
        self.user32 = user32


def _fake_windows(monkeypatch: pytest.MonkeyPatch) -> _FakeUser32:
    user32 = _FakeUser32()
    monkeypatch.setattr(overlay, "IS_WIN", True)
    monkeypatch.setattr(overlay, "_windll", lambda: _FakeWindll(user32))
    return user32


def test_clearing_the_exclusion_actually_clears_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """A window that was excluded is capturable after `exclude=False`.

    Skipping the call instead of clearing it left the window excluded, so the one
    thing a caller asks for with False did not happen. The affinity is what the
    demo capture depends on, so it is asserted, not inferred from the return value.
    """
    user32 = _fake_windows(monkeypatch)

    excluded = overlay.apply(1234, exclude=True)
    assert excluded.excluded is True
    assert user32.affinity == overlay.WDA_EXCLUDEFROMCAPTURE

    cleared = overlay.apply(1234, exclude=False)
    assert cleared.excluded is False
    assert user32.affinity == overlay.WDA_NONE
    assert user32.calls == [overlay.WDA_EXCLUDEFROMCAPTURE, overlay.WDA_NONE]

    again = overlay.apply(1234, exclude=True)
    assert again.excluded is True
    assert user32.affinity == overlay.WDA_EXCLUDEFROMCAPTURE


def test_the_styles_survive_a_clear(monkeypatch: pytest.MonkeyPatch) -> None:
    user32 = _fake_windows(monkeypatch)
    applied = overlay.apply(1234, exclude=False)
    assert applied.click_through is True
    assert user32.style & overlay.WS_EX_TRANSPARENT


@pytest.mark.windows
@WINDOWS
def test_a_real_excluded_window_reports_itself_capturable_after_a_clear() -> None:
    """The real API, on a real window: GetWindowDisplayAffinity agrees with us."""
    import tkinter as tk

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        # Not a product failure: this Python has no usable Tcl/Tk runtime, so there
        # is no real window to ask. Skipped by name, with the reason, so it shows in
        # the report instead of reading as a regression or passing by luck.
        pytest.skip(f"no usable Tcl/Tk on this machine: {exc}"[:200])
    try:
        applied = overlay.prepare_tk_window(root, exclude=True)
        assert applied is not None and applied.excluded is True
        cleared = overlay.apply(applied.hwnd, exclude=False)
        assert cleared.excluded is False
        reading = ctypes.c_uint(overlay.WDA_EXCLUDEFROMCAPTURE)
        assert overlay._windll().user32.GetWindowDisplayAffinity(applied.hwnd, ctypes.byref(reading))
        assert reading.value == overlay.WDA_NONE
    finally:
        root.destroy()
