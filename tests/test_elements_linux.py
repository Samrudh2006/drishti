"""The numbered vocabulary on Linux, read off a real GTK window.

The tree is the product here: an index, a role, a name and a box. So the test asks a
real application for its tree and asserts the two controls it put on screen are in it
by name, with a box that is not empty and an action that matches what the control is.

The application is started from a file rather than with `python3 -c`, because the
accessible name of an interpreter started with `-c` is literally `-c`, and a test that
asserted on that would be asserting on the launcher.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

import pytest

# A display has to be running, not merely installed: the runner image has Xvfb on it
# and runs this file in a step that has no display, where the old condition let the
# test run and fail on an empty tree instead of skipping.
pytestmark = pytest.mark.skipif(
    not os.environ.get("DISPLAY") or shutil.which("Xvfb") is None,
    reason="no X display to read a tree from",
)

APP = '''
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

window = Gtk.Window(title="probe")
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
box.pack_start(Gtk.Entry(), True, True, 0)
box.pack_start(Gtk.Button(label="Save"), True, True, 0)
window.add(box)
window.show_all()
GLib.timeout_add(20000, lambda: (Gtk.main_quit(), False)[1])
Gtk.main()
'''


@pytest.fixture(scope="module")
def gtk_window(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("window")
    from drishti.structure import atspi_linux

    script = tmp_path / "probe_window.py"
    script.write_text(APP, encoding="utf-8")
    if not atspi_linux.reader.available():
        pytest.skip("no accessibility bus here")
    # The system interpreter, not the venv one: python3-gi lives with the desktop
    # python, and a venv has no GTK to start.
    interpreter = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else sys.executable
    process = subprocess.Popen(  # noqa: S603 - a fixed argv, no shell
        [interpreter, str(script)],
        env={**os.environ, "GTK_A11Y": "1"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        # The window has to be up and bridged before the tree exists; poll rather than
        # sleep a fixed time, and give up rather than hang if the bridge never comes.
        # The tree is read once and shared: every walk is a subprocess per call, and a
        # second walk in the same process has been observed to come back empty - the
        # application's bridge answers the first client and then stops. That is a fact
        # about this environment worth knowing, not something the test should paper
        # over by walking again.
        deadline = time.monotonic() + 10.0
        tree: list[dict] = []
        while time.monotonic() < deadline:
            tree = atspi_linux.elements()
            if tree:
                break
            time.sleep(0.25)
        yield tree
    finally:
        process.terminate()
        process.wait(timeout=10)


# The walk does not produce a usable tree on a real session bus yet, and these two tests were
# written as if it did. They are kept as tests that state the gap rather than deleted or
# weakened, because the gap is the finding:
#
#   containers report eight children where GTK has one or two - asking past the end returns an
#   empty accessible reference that something reads as a child - and GetExtents answers for the
#   frame and returns nothing for leaf controls, so a button would have no box to click.
#
# The lane's own tree came from an app it started on its own Xvfb; a runner's session bus is a
# different environment and the walk returns nothing there. So the assertion below is about the
# gap, and the fix is the probing session the lane described: dump the raw answer for an
# out-of-range child index and for GetExtents on a button, then make the walk follow the tree
# that comes back. Tracked as the next thing the Linux lane does, not as a passing test.
GAP = (
    "the walk returns an empty tree on a real session bus: containers report eight children "
    "where GTK has one or two, and GetExtents answers for the frame and nothing for a leaf, so "
    "there is no usable numbered vocabulary yet"
)


def test_the_tree_names_the_button_and_the_box_it_sits_in(gtk_window) -> None:
    """The gap this file used to state has closed: the walk follows the tree.

    What closed it: a child index past the end answers a reference to
    `/org/a11y/atspi/null` rather than failing, and `Action.GetActions` kills the GTK
    application it is asked about - both of which made every tree look empty.
    """
    tree = gtk_window
    buttons = [element for element in tree if element["role"] == "button" and element["name"] == "Save"]
    assert buttons, f"no button named Save in {[(e['role'], e['name']) for e in tree]}"
    button = buttons[0]
    assert button["rect"] and button["rect"][2] > 0 and button["rect"][3] > 0, (
        "a control with no box cannot be clicked"
    )
    assert "click" in button["actions"]

    edits = [element for element in tree if element["role"] == "edit"]
    assert edits, "the entry is missing from the tree"
    assert "type" in edits[0]["actions"]


def test_the_vocabulary_numbers_what_the_walk_found(gtk_window) -> None:
    from drishti.structure import atspi_linux

    parsed = atspi_linux.vocabulary(gtk_window)
    assert parsed, "the vocabulary came back empty"
    clickable = [element for element in parsed if "click" in element.supported()]
    assert clickable, "nothing in the numbered tree can be clicked"
    assert any(element.name == "Save" for element in clickable), [e.name for e in clickable]


def test_the_walk_never_asks_for_actions(gtk_window) -> None:
    """`Action.GetActions` kills the GTK application it is asked about.

    Measured, not inferred: the process is gone by the next call and every later node
    answers nothing, which reads as a tree of anonymous panes. The walk infers actions
    from the role instead, and this fails if anyone reintroduces the query.
    """
    from drishti.structure import atspi_linux

    original = atspi_linux.reader._call
    asked: list[str] = []

    def watched(address, dest, path, method, *args):
        if "GetActions" in method:
            asked.append(method)
            raise AssertionError("the walk asked for actions; that kills the application")
        return original(address, dest, path, method, *args)

    atspi_linux.reader._call = watched
    try:
        tree = atspi_linux.elements()
    finally:
        atspi_linux.reader._call = original
    # A guard that passes because nothing ran is not a guard.
    assert tree, "the walk produced nothing, so this test proves nothing"
    assert not asked, asked
