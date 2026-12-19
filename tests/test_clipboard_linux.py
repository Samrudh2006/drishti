"""Typing text the keyboard layout cannot press, by pasting it.

A non-ASCII keysym types nothing on this X server (measured on Tk and GTK), so
text that contains one goes through the clipboard: own the selection, answer the
application's request, send the paste key, hand the clipboard back. This proves it
against a real GTK entry and reads the result back over AT-SPI, so the assertion
is on what the field holds, not on what we believe we sent.

Needs the same three things as the read-back test - a session bus, at-spi2-core and
an application that speaks AT-SPI - plus XTest. Each missing piece is a skip that
names it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

import pytest

pytestmark = [
    pytest.mark.linux,
    pytest.mark.skipif(
        not sys.platform.startswith("linux"), reason="this is the Linux clipboard path"
    ),
]

APP = """
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib
window = Gtk.Window()
entry = Gtk.Entry()
window.add(entry)
window.show_all()
entry.grab_focus()
GLib.timeout_add(8000, lambda: (Gtk.main_quit(), False)[1])
Gtk.main()
"""

TELUGU = "\u0c26\u0c43\u0c37\u0c4d\u0c1f\u0c3f"  # drishti


def _gtk_python() -> str:
    for candidate in ("/usr/bin/python3", shutil.which("python3") or ""):
        if candidate and os.path.exists(candidate):
            probe = subprocess.run(
                [candidate, "-c", "import gi; gi.require_version('Gtk','3.0')"],
                capture_output=True,
                text=True,
            )
            if probe.returncode == 0:
                return candidate
    pytest.skip("no interpreter with python3-gi here, so there is no application to type into")


def _ready():
    """An actor with a focused GTK window, or a skip naming what is missing."""
    from drishti.act import atspi_linux
    from drishti.actor_linux import LinuxActor, have_actor

    if shutil.which("gdbus") is None:
        pytest.skip("gdbus is not installed, so the result could not be read back")
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        pytest.skip("no session bus (run under dbus-run-session)")
    if not have_actor():
        pytest.skip("no X display with XTest on this host")
    app = subprocess.Popen(  # noqa: S603 - a fixed argv with a fixed script
        [_gtk_python(), "-c", APP],
        env={**os.environ, "GTK_A11Y": "1"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    actor = LinuxActor()
    deadline = time.monotonic() + 20.0
    windows: list[int] = []
    while time.monotonic() < deadline and not windows:
        windows = actor._windows()
        if not windows:
            time.sleep(0.25)
    if not windows:
        app.terminate()
        actor.close()
        pytest.skip("the application never put a window on screen")
    actor._x.raise_and_focus(windows[-1])
    time.sleep(0.3)
    return actor, app, atspi_linux


def test_telugu_is_pasted_and_the_acknowledgement_quotes_the_field() -> None:
    actor, app, reader = _ready()
    try:
        done = actor.run({"line": f"type {TELUGU}"})
        assert done["did"] == f"typed {len(TELUGU)} chars into the screen"
        assert done.get("text") == TELUGU, done
        assert reader.read_focused_text() == TELUGU
    finally:
        actor.close()
        app.terminate()
        app.wait(timeout=5)


def test_the_clipboard_is_given_back_after_the_paste() -> None:
    actor, app, _ = _ready()
    try:
        before = actor._x.selection_owner()
        actor.run({"line": f"type {TELUGU}"})
        after = actor._x.selection_owner()
        # Ours is destroyed after the paste, so the owner is either the one that had
        # it before or nobody - never the window this module created.
        assert after == before
    finally:
        actor.close()
        app.terminate()
        app.wait(timeout=5)


def test_ascii_still_goes_through_the_keyboard_and_not_the_clipboard() -> None:
    actor, app, _ = _ready()
    try:
        before = actor._x.selection_owner()
        done = actor.run({"line": "type hello"})
        assert done.get("text") == "hello"
        assert actor._x.selection_owner() == before  # nothing took the clipboard
    finally:
        actor.close()
        app.terminate()
        app.wait(timeout=5)
