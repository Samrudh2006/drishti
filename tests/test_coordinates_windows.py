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

# The window this measures used to be a Tk root, and that was the defect rather than the
# measurement: Tk draws its controls itself and needs a Tcl/Tk installation that the runner
# image does not reliably have, so on those runs the probe drew nothing, UI Automation
# returned a window with no box, and the row printed no numbers. This is a real Win32 window
# with a real child control, built by user32 in a child process, so the two rectangles being
# compared - user32's GetWindowRect and UI Automation's box - are both taken from a window
# Windows itself made. Same title, same place on the desktop, same size as the Tk one, so the
# comparison below still means what it meant.
APP = '''
import ctypes
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                             wintypes.WPARAM, wintypes.LPARAM)

user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.GetMessageW.restype = ctypes.c_int
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                               wintypes.UINT, wintypes.UINT]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]

WS_OVERLAPPEDWINDOW = 0x00CF0000
WS_CHILD, WS_VISIBLE, WS_TABSTOP = 0x40000000, 0x10000000, 0x00010000
SW_SHOW = 5


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR),
    ]


def proc(hwnd, msg, wparam, lparam):
    if msg == 0x0002:  # WM_DESTROY
        user32.PostQuitMessage(0)
        return 0
    return int(user32.DefWindowProcW(hwnd, msg, wparam, lparam))


def main():
    hinstance = kernel32.GetModuleHandleW(None)
    klass = WNDCLASSW()
    klass.lpfnWndProc = WNDPROC(proc)
    klass.hInstance = hinstance
    klass.hbrBackground = wintypes.HBRUSH(6)
    klass.lpszClassName = "DrishtiCoordinateProbe"
    if not user32.RegisterClassW(ctypes.byref(klass)):
        raise SystemExit("RegisterClassW refused")

    hwnd = user32.CreateWindowExW(
        0, "DrishtiCoordinateProbe", "drishti-coordinate-probe", WS_OVERLAPPEDWINDOW,
        200, 150, 300, 160, None, None, hinstance, None,
    )
    if not hwnd:
        raise SystemExit("CreateWindowExW gave no window")

    user32.CreateWindowExW(0, "BUTTON", "Save", WS_CHILD | WS_VISIBLE | WS_TABSTOP,
                           16, 16, 120, 32, hwnd, 1001, hinstance, None)

    user32.ShowWindow(hwnd, SW_SHOW)
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


main()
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
    errors = (tmp_path / "coordinate_window.err").open("wb")
    process = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
        [sys.executable, str(script)], stderr=errors
    )
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    try:
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            if user32.FindWindowW(None, TITLE):
                break
            if process.poll() is not None:
                break
            time.sleep(0.25)
        if not user32.FindWindowW(None, TITLE):
            errors.close()
            said = (tmp_path / "coordinate_window.err").read_text(
                encoding="utf-8", errors="replace"
            )
            pytest.fail(
                "the probe window never appeared on the desktop, so there were no two "
                f"rectangles to compare; the probe process said: {said[-400:] or '(nothing)'}"
            )
        yield
    finally:
        process.terminate()
        process.wait(timeout=10)
        if not errors.closed:
            errors.close()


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
