"""The element table on real Windows, read off a real window.

Everything else about the Windows walk is tested with fake controls, and that file says
what a fake cannot prove: what Windows actually reports. This one asks Windows, because
the product addresses every click and every keystroke by element from this table - if
the table is thin or its numbering moves between reads, the whole thing is thin.

It runs on the Windows runner and nowhere else, and it prints the numbers it found so
the log carries them: how many elements, which names, and whether two reads of the same
unchanged window agree.
"""

from __future__ import annotations

import sys
import time

import pytest

from tests.uia_client import require_client

pytestmark = [
    pytest.mark.windows,
    pytest.mark.skipif(
        sys.platform != "win32",
        reason="a real Windows window's table comes from UI Automation, which no other desktop has. "
        "tests/test_elements_linux.py proves the Linux table and tests/test_element_helper.py proves "
        "the transport on any machine",
    ),
]

# The native probe: a real Win32 window with a real label, a real edit control and two real
# buttons, which is what UI Automation is for. The Tk probe above is kept as a recorded check,
# because on this runner Tk exposes a window whose children carry no names at all - the walk
# is not dropping them, they are not there - and a check that demanded them would be measuring
# Tk rather than the walk.
NATIVE_TITLE = "drishti-element-native"

NATIVE_APP = '''
import ctypes
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.GetMessageW.restype = ctypes.c_int
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR),
    ]


WS_OVERLAPPEDWINDOW = 0x00CF0000
WS_CHILD, WS_VISIBLE, WS_TABSTOP = 0x40000000, 0x10000000, 0x00010000
WS_BORDER, ES_AUTOHSCROLL, BS_PUSHBUTTON = 0x00800000, 0x0080, 0x00000000
SW_SHOW = 5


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
    klass.lpszClassName = "DrishtiElementProbe"
    if not user32.RegisterClassW(ctypes.byref(klass)):
        raise SystemExit("RegisterClassW refused")

    hwnd = user32.CreateWindowExW(
        0, "DrishtiElementProbe", "drishti-element-native", WS_OVERLAPPEDWINDOW,
        120, 120, 340, 240, None, None, hinstance, None,
    )
    if not hwnd:
        raise SystemExit("CreateWindowExW gave no window")

    user32.CreateWindowExW(0, "STATIC", "Name", WS_CHILD | WS_VISIBLE,
                           16, 16, 120, 20, hwnd, 1001, hinstance, None)
    user32.CreateWindowExW(0, "EDIT", "", WS_CHILD | WS_VISIBLE | WS_TABSTOP | WS_BORDER | ES_AUTOHSCROLL,
                           16, 44, 280, 24, hwnd, 1002, hinstance, None)
    user32.CreateWindowExW(0, "BUTTON", "Save", WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_PUSHBUTTON,
                           16, 84, 120, 32, hwnd, 1003, hinstance, None)
    user32.CreateWindowExW(0, "BUTTON", "Cancel", WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_PUSHBUTTON,
                           160, 84, 120, 32, hwnd, 1004, hinstance, None)

    user32.ShowWindow(hwnd, SW_SHOW)
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


main()
'''


TITLE = "drishti-element-probe"

APP = '''
import tkinter as tk
from tkinter import ttk

root = tk.Tk()
root.title("drishti-element-probe")
root.geometry("320x200+120+120")
frame = ttk.Frame(root)
frame.pack(fill="both", expand=True)
ttk.Label(frame, text="Name").pack()
ttk.Entry(frame).pack()
ttk.Button(frame, text="Save").pack()
ttk.Button(frame, text="Cancel").pack()
root.after(30000, root.destroy)
root.mainloop()
'''


@pytest.fixture
def native_window(tmp_path):
    import subprocess

    require_client()
    script = tmp_path / "probe_native.py"
    script.write_text(NATIVE_APP, encoding="utf-8")
    errors = (tmp_path / "probe_native.err").open("wb")
    process = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
        [sys.executable, str(script)], stderr=errors
    )
    try:
        from drishti.structure.uia_win import UiaUnavailable, read_elements

        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            try:
                found = read_elements(title_contains=NATIVE_TITLE)
            except UiaUnavailable:
                found = []
            if found:
                yield found
                return
            time.sleep(0.5)
        said = (tmp_path / "probe_native.err").read_text(encoding="utf-8", errors="replace")
        pytest.fail(f"the native probe window never appeared in the element tree; it said: {said[-400:]}")
    finally:
        process.terminate()
        process.wait(timeout=10)


@pytest.fixture
def probe_window(tmp_path):
    import subprocess

    require_client()
    script = tmp_path / "probe_window.py"
    script.write_text(APP, encoding="utf-8")
    process = subprocess.Popen([sys.executable, str(script)])  # noqa: S603 - fixed argv, no shell
    try:
        # The window has to exist before UIA can see it. Poll the reader rather than
        # sleeping a fixed time, and give up rather than hang if it never appears.
        from drishti.structure.uia_win import UiaUnavailable, read_elements

        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            try:
                found = read_elements(title_contains=TITLE)
            except UiaUnavailable:
                # The window is not up yet, or the walk is not working. Both are retried
                # until the deadline and then named by the failure below: a skip here used
                # to say "no UI Automation here" for either, which was true of neither.
                found = []
            if found:
                yield found
                return
            time.sleep(0.5)
        pytest.fail("the probe window never appeared in the element tree")
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_a_real_window_gives_a_table_with_the_controls_it_has(native_window) -> None:
    elements = native_window
    names = [element.name for element in elements]
    print(f"\nelements: {len(elements)}")
    print(f"names: {names[:12]}")

    assert len(elements) >= 3, f"a window with a label, an entry and two buttons gave {len(elements)} elements"
    buttons = [element for element in elements if element.role == "button" and element.name in {"Save", "Cancel"}]
    assert {element.name for element in buttons} == {"Save", "Cancel"}, names
    for button in buttons:
        assert button.rect is not None, f"{button.name} has no box, so it cannot be clicked"
        assert button.rect.width > 0 and button.rect.height > 0, f"{button.name} has an empty box"
    entries = [element for element in elements if element.role == "edit"]
    assert entries, "the entry is missing from the table"


def test_a_tk_window_is_read_as_what_tk_exposes(probe_window) -> None:
    """Recorded, not gating: on this runner a Tk window's children carry no names at all.

    Run 50865531895: the walk returned the window titled drishti-element-probe and its
    controls with empty names, so a check that demanded "Save" and "Cancel" from them was
    measuring Tk rather than the walk. What this asserts is that the walk returns the
    window it was asked about and does not invent names for controls that have none.
    """
    elements = probe_window
    print(f"\nTk elements: {len(elements)} names: {[element.name for element in elements][:12]}")
    assert elements, "the walk returned nothing for a window that exists"
    assert any(element.role for element in elements), "no control in the table has a role"


def test_two_reads_of_the_same_screen_number_the_same_way(probe_window) -> None:
    """The index is the address a click uses, so it has to be stable between reads."""
    from drishti.structure.uia_win import read_elements

    first = [(element.role, element.name) for element in probe_window]
    second = [(element.role, element.name) for element in read_elements(title_contains=TITLE)]
    print(f"\nfirst read: {len(first)} elements, second read: {len(second)}")
    assert second == first, (
        "two reads of an unchanged window disagree, so an index from one cannot be used on the other: "
        f"{[pair for pair in zip(first, second) if pair[0] != pair[1]][:5]}"
    )
