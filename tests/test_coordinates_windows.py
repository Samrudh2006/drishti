"""Coordinates on Windows: is the element table in the same space the pointer uses?

A click is a pair of physical pixels. If the table reports something else - logical
pixels, or coordinates relative to a monitor - the click lands somewhere else and
nothing says so. Two facts decide it, and both are measurable on the runner:

* the process is per-monitor DPI aware, so Windows stops scaling coordinates for it;
* a rectangle from UI Automation agrees with the same window's own Win32 rectangle.

The second is the one that catches a scaling bug: at 150 percent a process that is not
aware sees numbers that are 1.5 times off, and the two rectangles disagree by exactly
that factor. The runner is at 100 percent, so this cannot prove 150 percent - it proves
the spaces agree where it can see them, and the awareness assertion is what covers the
rest, because it is the flag that decides whether Windows scales us at all.
"""

from __future__ import annotations

import ctypes
import sys
import time

import pytest

from tests.uia_client import require_client

pytestmark = [
    pytest.mark.windows,
    pytest.mark.skipif(
        sys.platform != "win32",
        reason="both rectangles this compares are Windows calls - user32's GetWindowRect and UI "
        "Automation's box for the same window - so there is nothing to compare on another desktop",
    ),
]

TITLE = "drishti-coordinate-probe"

APP = '''
import tkinter as tk
from tkinter import ttk

root = tk.Tk()
root.title("drishti-coordinate-probe")
root.geometry("300x160+200+150")
ttk.Button(root, text="Save").pack()
root.after(30000, root.destroy)
root.mainloop()
'''


def test_the_process_is_per_monitor_dpi_aware() -> None:
    """Not aware means Windows lies about coordinates above 100 percent, silently."""
    if sys.platform != "win32":
        pytest.skip("Windows only")
    from drishti._win32 import ensure_dpi_aware

    ensure_dpi_aware()  # the same call the product makes before acting

    shcore = ctypes.WinDLL("shcore")
    awareness = ctypes.c_int()
    assert shcore.GetProcessDpiAwareness(None, ctypes.byref(awareness)) == 0
    print(f"\nprocess DPI awareness: {awareness.value} (2 is per-monitor)")
    assert awareness.value == 2, f"the process is not per-monitor aware: {awareness.value}"


@pytest.fixture
def probe_window(tmp_path):
    import subprocess

    script = tmp_path / "coordinate_window.py"
    script.write_text(APP, encoding="utf-8")
    process = subprocess.Popen([sys.executable, str(script)])  # noqa: S603 - fixed argv, no shell
    try:
        time.sleep(3.0)
        yield
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_the_table_and_the_window_agree_on_where_the_window_is(probe_window) -> None:
    from drishti.structure.uia_win import read_elements

    require_client()
    elements = read_elements(title_contains=TITLE)
    assert elements, "the probe window produced no elements"

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    hwnd = user32.FindWindowW(None, TITLE)
    assert hwnd, "the probe window was not found by title"

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    window = RECT()
    assert user32.GetWindowRect(hwnd, ctypes.byref(window))
    frame = next((element for element in elements if element.rect is not None), None)
    assert frame is not None, "no element in the table had a box"
    print(f"\nWin32 window rect: {window.left},{window.top},{window.right},{window.bottom}")
    print(f"UIA frame rect:    {frame.rect}")

    # The frame's box should sit inside the window's own rectangle; a scaling mismatch
    # shows up as an offset proportional to the ratio between the two spaces.
    assert abs(frame.rect.x - window.left) <= 40, (frame.rect, window.left)
    assert abs(frame.rect.y - window.top) <= 60, (frame.rect, window.top)


def test_every_monitor_has_a_place_in_the_virtual_desktop() -> None:
    """A second monitor is a negative or offset origin, and the capture code says so."""
    if sys.platform != "win32":
        pytest.skip("Windows only")
    from drishti.capture.displays_win import list_displays

    displays = list_displays()
    assert displays, "no displays reported"
    user32 = ctypes.WinDLL("user32")
    left = user32.GetSystemMetrics(76)    # SM_XVIRTUALSCREEN
    top = user32.GetSystemMetrics(77)     # SM_YVIRTUALSCREEN
    width = user32.GetSystemMetrics(78)   # SM_CXVIRTUALSCREEN
    height = user32.GetSystemMetrics(79)  # SM_CYVIRTUALSCREEN
    print(f"\nvirtual desktop: {left},{top} {width}x{height}; {len(displays)} display(s)")
    for display in displays:
        assert display.x >= left and display.y >= top, (display, left, top)
        assert display.x + display.width_pt <= left + width + 1, (display, left, width)
        assert display.y + display.height_pt <= top + height + 1, (display, top, height)
