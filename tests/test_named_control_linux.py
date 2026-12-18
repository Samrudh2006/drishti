"""One real task on a Linux desktop: find a control by name, press it, type, read back.

This is the whole chain the product claims, on a real X server and a real accessibility
bus, with no fake anywhere in it:

1. the tree is read over AT-SPI, and the controls arrive as numbered elements with a
   role, a name and a box;
2. a name a person would say is resolved to one of those elements by the product's own
   resolver (`client/byname.py`, the one the packaged client clicks with);
3. the pointer goes to that element's box and XTest presses it, and the application's
   own callback fires - the marker file is the application saying so, not us;
4. a line is typed into the entry found the same way, and read back over AT-SPI, which
   is the only step that can tell "78 characters posted" from "78 characters shown".

What it does not prove: that a compositor exists (Xvfb has none), that a window manager
places the window (there is none, so the test focuses it itself), or anything at all
about macOS. Those are named in docs/PLATFORMS.md rather than assumed here.

It needs a display, a session bus, at-spi2-core and python3-gi, and it skips with the
reason when any of them is missing - never a quiet pass.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="this is the Linux desktop chain"
)

APP = '''
import gi, sys
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

marker = sys.argv[1]
window = Gtk.Window(title="named probe")
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
entry = Gtk.Entry()
entry.get_accessible().set_name("Name")
button = Gtk.Button(label="Save")

def on_save(_button):
    with open(marker, "w", encoding="utf-8") as handle:
        handle.write("save pressed")
    return True

button.connect("clicked", on_save)
box.pack_start(entry, True, True, 0)
box.pack_start(button, True, True, 0)
window.add(box)
window.show_all()
entry.grab_focus()
GLib.timeout_add(30000, lambda: (Gtk.main_quit(), False)[1])
Gtk.main()
'''


def _gtk_python() -> str:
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
    pytest.skip("no interpreter with python3-gi here, so there is no AT-SPI application to drive")


def _reader() -> object:
    from drishti.act import atspi_linux

    if shutil.which("gdbus") is None:
        pytest.skip("gdbus is not installed, so AT-SPI cannot be reached from this process")
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        pytest.skip("no session bus (run under dbus-run-session)")
    return atspi_linux


def _backend() -> object:
    from drishti.act.backend import live_backend

    try:
        return live_backend()
    except RuntimeError as exc:
        pytest.skip(f"no live input here: {exc}")


class Probe:
    """The application, on screen, focused, with its tree readable."""

    def __init__(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        self.marker = tmp_path / "clicked.txt"
        self.process = subprocess.Popen(  # noqa: S603 - a fixed argv with a fixed script
            [_gtk_python(), "-c", APP, str(self.marker)],
            env={**os.environ, "GTK_A11Y": "1"},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._focus()

    def _focus(self) -> None:
        """Give the window the X keyboard focus: with no window manager, nothing will."""
        from drishti.actor_linux import LinuxActor

        actor = LinuxActor()
        try:
            deadline = time.monotonic() + 20.0
            mapped: list[int] = []
            while time.monotonic() < deadline and not mapped:
                mapped = actor._windows()  # only mapped windows: focus on a hidden one is BadMatch
                if not mapped:
                    time.sleep(0.25)
            assert mapped, "the application never put a window on screen"
            actor._x.raise_and_focus(mapped[-1])
        finally:
            actor.close()
        time.sleep(0.3)

    def tree(self, role: str = "", name: str = "") -> list[dict]:  # type: ignore[type-arg]
        """The tree, polled until it holds the control we are looking for."""
        from drishti.structure import atspi_linux

        deadline = time.monotonic() + 20.0
        tree: list[dict] = []  # type: ignore[type-arg]
        while time.monotonic() < deadline:
            tree = atspi_linux.elements()
            if any((not role or e["role"] == role) and (not name or e["name"] == name) for e in tree):
                return tree
            time.sleep(0.25)
        return tree

    def close(self) -> None:
        self.process.terminate()
        self.process.wait(timeout=10)


@pytest.fixture()
def probe(tmp_path):  # type: ignore[no-untyped-def]
    _reader()
    app = Probe(tmp_path)
    try:
        yield app
    finally:
        app.close()


def _found(tree: list[dict], name: str):  # type: ignore[type-arg,no-untyped-def]
    from drishti.client.byname import find
    from drishti.structure.elements import tree_from_json

    return find(tree_from_json({"elements": tree}), name)


def test_a_control_found_by_name_is_pressed_and_the_application_says_so(probe) -> None:  # type: ignore[no-untyped-def]
    """The click is proved by the button's own callback writing the marker file.

    A click that merely returned 0 from XTest would be the same sentence whether it
    landed on Save or on the window frame. The file can only exist if GTK delivered the
    press to the control we named.
    """
    from drishti.act.target import click_rect

    tree = probe.tree(role="button", name="Save")
    found = _found(tree, "Save")
    assert found.element is not None, f"no control named Save in {[(e['role'], e['name']) for e in tree]}"
    element = found.element
    assert element.rect is not None and element.rect.width > 0 and element.rect.height > 0
    assert "click" in element.supported(), element.supported()

    backend = _backend()
    where = click_rect(backend, element.rect)
    assert where is not None

    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline and not probe.marker.exists():
        time.sleep(0.05)
    assert probe.marker.exists(), f"the click at {where} never reached the button named Save"
    assert probe.marker.read_text(encoding="utf-8") == "save pressed"


def test_a_line_typed_into_the_named_entry_is_read_back(probe) -> None:  # type: ignore[no-untyped-def]
    """Click the entry by name, type a line, and read what the field now shows.

    This is the acceptance test that would have caught a client that reports typing it
    never did: the answer comes from the application's own accessibility tree, not from
    the number of events we posted.
    """
    from drishti.act.events import OSEvent
    from drishti.act.target import click_rect

    reader = _reader()
    tree = probe.tree(role="edit", name="Name")
    found = _found(tree, "Name")
    assert found.element is not None, f"no control named Name in {[(e['role'], e['name']) for e in tree]}"
    assert found.element.rect is not None
    assert "type" in found.element.supported(), found.element.supported()

    backend = _backend()
    assert click_rect(backend, found.element.rect) is not None
    time.sleep(0.3)
    backend.post(OSEvent(kind="unicode", text="hello from linux"))

    shown = None
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        shown = reader.read_focused_text()  # type: ignore[attr-defined]
        if shown == "hello from linux":
            break
        time.sleep(0.25)
    assert shown == "hello from linux", f"the field shows {shown!r} after typing into it"
