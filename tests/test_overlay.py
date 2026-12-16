"""The indicator must not swallow clicks and must not appear in the frame."""

from __future__ import annotations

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
