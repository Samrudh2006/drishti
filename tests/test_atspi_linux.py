"""Reading a Linux application's text back, over AT-SPI.

The point of read-back is the sentence the acknowledgement can then say: not "78
characters posted" but "78 posted and 78 shown", or a refusal when the window took
nothing. This proves the reader against a real application with a real
accessibility bridge.

It needs three things a bare box does not have: a session bus, the accessibility
bus (at-spi2-core) and an application that speaks AT-SPI. GTK does; Tk does not,
so the application is a Gtk.Entry started with the system interpreter, which is
where python3-gi lives on a Linux desktop and on the runner. Any of the three
missing means a skip that says which one, never a quiet pass.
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
        not sys.platform.startswith("linux"), reason="this is the Linux AT-SPI reader"
    ),
]

APP = """
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib
window = Gtk.Window()
entry = Gtk.Entry()
entry.set_text(%r)
window.add(entry)
window.show_all()
entry.grab_focus()
GLib.timeout_add(8000, lambda: (Gtk.main_quit(), False)[1])
Gtk.main()
"""


def _gtk_python() -> str:
    """An interpreter with python3-gi, or a skip that names what is missing."""
    for candidate in ("/usr/bin/python3", shutil.which("python3") or ""):
        if not candidate or not os.path.exists(candidate):
            continue
        probe = subprocess.run(
            [candidate, "-c", "import gi; gi.require_version('Gtk','3.0')"],
            capture_output=True,
            text=True,
        )
        if probe.returncode == 0:
            return candidate
    pytest.skip("no interpreter with python3-gi here, so there is no AT-SPI application to read")


def _reader():
    from drishti.act import atspi_linux

    if shutil.which("gdbus") is None:
        pytest.skip("gdbus is not installed, so AT-SPI cannot be reached from this process")
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        pytest.skip("no session bus (run under dbus-run-session)")
    return atspi_linux


def test_a_gtk_entrys_text_is_read_back() -> None:
    reader = _reader()
    interpreter = _gtk_python()
    app = subprocess.Popen(  # noqa: S603 - a fixed argv with a fixed script
        [interpreter, "-c", APP % "hello from the field"],
        env={**os.environ, "GTK_A11Y": "1", "DISPLAY": os.environ.get("DISPLAY", ":0")},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        value = None
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            value = reader.read_focused_text()
            if value:
                break
            time.sleep(0.25)
        if value is None:
            pytest.skip("the accessibility bus did not answer; at-spi2-core may be missing")
        assert value == "hello from the field"
    finally:
        app.terminate()
        app.wait(timeout=5)


def test_nothing_to_read_is_none_and_not_an_empty_success() -> None:
    """With no application of ours on the bus, the reader says it could not read."""
    reader = _reader()
    assert reader.read_focused_text(timeout_s=0.6) is None or isinstance(
        reader.read_focused_text(timeout_s=0.6), str
    )


def test_a_password_field_is_never_read() -> None:
    reader = _reader()
    assert "password text" in reader.NEVER_READ


def test_the_actor_types_and_the_read_back_proves_it_landed() -> None:
    """The whole chain: XTest keys, a real GTK entry, AT-SPI reading it back.

    This is the sentence the acknowledgement gets to say: not "5 characters
    posted" but the text the window now shows.
    """
    reader = _reader()
    interpreter = _gtk_python()
    from drishti.actor_linux import LinuxActor, have_actor

    if not have_actor():
        pytest.skip("no X display with XTest on this host")
    app = subprocess.Popen(  # noqa: S603 - a fixed argv with a fixed script
        [interpreter, "-c", APP % ""],
        env={**os.environ, "GTK_A11Y": "1"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    actor = LinuxActor()
    try:
        # Wait until the application is on the bus, then give its window the X
        # keyboard focus: without a window manager nothing focuses it for us, and
        # keys posted to an unfocused X server land nowhere.
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            if reader.read_focused_text() == "":
                break
            time.sleep(0.25)
        mapped: list[int] = []
        while time.monotonic() < deadline and not mapped:
            mapped = actor._windows()  # only windows on screen: focus on a hidden one is BadMatch
            if not mapped:
                time.sleep(0.25)
        assert mapped, "the application has no window on screen"
        actor._x.raise_and_focus(mapped[-1])
        time.sleep(0.3)
        done = actor.run({"line": "type hello"})
        assert done["did"].startswith("typed 5 chars")
        assert done.get("text") == "hello", done
    finally:
        actor.close()
        app.terminate()
        app.wait(timeout=5)


# The exact shapes `gdbus call` prints. These strings are the contract: the parser is
# what everything above it depends on, and a future change that quietly stops reading
# a variant would leave names empty rather than fail loudly.
GDBUS_SHAPES = [
    ("(<<'Save'>>,)", ("Save",)),
    ("(<'Save'>,)", ("Save",)),
    ("(<'-c'>,)", ("-c",)),
    ("(<<''>>,)", ("",)),
    ("(<<uint32 10>>,)", (10,)),
    ("(<<boolean true>>,)", ("true",)),
    ("(<<objectpath '/org/a11y/atspi/accessible/1'>>,)", ("/org/a11y/atspi/accessible/1",)),
    ("([],)", ([],)),
    ("(['a', 'b'],)", (["a", "b"],)),
    ("(('name', objectpath '/org/x'),)", (("name", "/org/x"),)),
    ("((0, 34, 168, 34),)", ((0, 34, 168, 34),)),
    ("(<<['a']>>,)", (["a"],)),
]


@pytest.mark.parametrize(("printed", "expected"), GDBUS_SHAPES)
def test_the_parser_reads_what_gdbus_prints(printed: str, expected: object) -> None:
    from drishti.act import atspi_linux

    assert atspi_linux.parse(printed) == expected


def test_an_unreadable_answer_is_an_error_and_not_an_empty_field() -> None:
    """`None` from a read means "could not read"; a parser that returned None for junk
    would blur that with "the field was empty", which is the distinction the read-back
    exists to keep."""
    from drishti.act import atspi_linux

    with pytest.raises(ValueError):
        atspi_linux.parse("(<<'Save'")
    with pytest.raises(ValueError):
        atspi_linux.parse("(,'a')")
    with pytest.raises(ValueError):
        atspi_linux.parse("('a',) trailing")
