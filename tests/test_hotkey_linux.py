"""The talk chord on Linux, proved by pressing it.

The Windows hook cannot run here and its logic is tested as pure state. What this
proves is the part that has to reach the X server: a passive grab on Ctrl+Alt+Space
delivers the press and the release, and nothing is reported twice.

The keys are pressed with XTest, which goes through the server's input pipeline, so a
grab sees them exactly as it would see a person's. A test that called the callbacks
directly would prove the callbacks work and nothing about the grab.
"""

from __future__ import annotations

import os
import shutil

import pytest

pytestmark = [
    pytest.mark.linux,
    pytest.mark.skipif(
        not os.environ.get("DISPLAY") or shutil.which("Xvfb") is None,
        reason="no X display to grab on",
    ),
]


def _display():
    from drishti._x11 import X11Error, open_display

    try:
        return open_display()
    except X11Error as missing:
        pytest.skip(f"no display: {missing}")


def test_the_chord_reports_one_press_and_one_release() -> None:
    from drishti.client import hotkey_linux

    display = _display()
    seen: list[str] = []
    hotkey = hotkey_linux.LinuxHotkey(lambda: seen.append("start"), lambda: seen.append("end"))
    try:
        hotkey.start()
        # Ctrl and Alt down first, then Space: the grab is on Space with those
        # modifiers, so the server delivers it only when both are held.
        ctrl = display.lib.XKeysymToKeycode(display.display, 0xFFE3)  # Control_L
        alt = display.lib.XKeysymToKeycode(display.display, 0xFFE9)   # Alt_L
        space = display.lib.XKeysymToKeycode(display.display, 0x20)
        for code in (ctrl, alt, space):
            display.key(code, True)
        display.sync()
        assert hotkey.poll_once(timeout=2.0) == "press"
        # A second press while holding is not a second start.
        assert hotkey.poll_once(timeout=0.2) in (None, "press")
        display.key(space, False)
        display.sync()
        assert hotkey.poll_once(timeout=2.0) == "release"
        for code in (alt, ctrl):
            display.key(code, False)
        display.sync()
    finally:
        hotkey.stop()
        display.close()
    assert seen == ["start", "end"]
