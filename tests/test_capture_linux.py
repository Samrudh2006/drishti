"""Screen capture on Linux, against a real X server.

The claim is narrow and worth proving exactly: Drishti grabs this machine's
screen, at the size the display list says, and what it grabs is the screen and
not an empty image. Xvfb's root is black, so "not blank" is proved by drawing a
window of a known colour and finding that colour in the frame.

Needs an X server; skips with the reason without one. CI runs it under Xvfb.
"""

from __future__ import annotations

import sys
import time

import pytest

pytestmark = [
    pytest.mark.linux,
    pytest.mark.skipif(
        not sys.platform.startswith("linux"), reason="this is the Linux capture path"
    ),
]


def _displays():
    from drishti._x11 import X11Error
    from drishti.capture.displays import list_displays

    try:
        found = list_displays()
    except X11Error as exc:
        pytest.skip(f"no X display on this host ({exc})")
    if not found:
        pytest.skip("this X server reports no monitors")
    return found


def test_the_display_list_comes_from_the_x_server() -> None:
    displays = _displays()
    assert displays[0].is_main
    assert displays[0].width_pt > 0 and displays[0].height_pt > 0
    assert displays[0].scale == 1.0  # X11 has no backing scale to divide by


def test_a_grab_is_the_screen_at_the_listed_size() -> None:
    displays = _displays()
    from drishti.capture.backends import make_backend

    backend = make_backend()
    frame = backend.grab(displays[0], 640)
    assert frame.width == 640
    assert frame.height == round(640 * displays[0].height_pt / displays[0].width_pt)


def test_a_window_of_a_known_colour_appears_in_the_frame() -> None:
    """The frame is the screen: a colour drawn on it is a colour found in it."""
    tk = pytest.importorskip("tkinter")
    displays = _displays()
    from drishti.capture.backends import make_backend

    root = tk.Tk()
    root.geometry("400x300+200+150")
    canvas = tk.Canvas(root, bg="#ff00ff", highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    try:
        root.update()
        time.sleep(0.3)
        frame = make_backend().grab(displays[0], 1280).convert("RGB")
        # The window is at 200,150 in screen pixels and the grab is scaled by
        # 1280/width, so the centre of the window maps to a point in the frame.
        scale = frame.width / displays[0].width_pt
        x = int((200 + 200) * scale)
        y = int((150 + 150) * scale)
        r, g, b = frame.getpixel((x, y))
        assert r > 200 and g < 60 and b > 200, f"the window's own colour was not in the frame: {(r, g, b)}"
    finally:
        root.destroy()
