"""The real helper, a real window, and a real fault - on the one machine that has one.

The transport is proved on any machine by `tests/test_element_helper.py`, with a scripted
child that dies the way a broken native call dies. What only Windows can prove is the
other half: that the real walk - UI Automation, over a window another process owns - comes
back through the helper as the same table, that the helper is per-monitor DPI aware (an
unaware helper gets virtualised rectangles and every click lands off by the scale factor),
and that a fault inside the real helper is survived by the parent with its exit code.

On a machine that is not Windows this file does not skip quietly: the skip names what it
could not prove and which test proves the half that does not need a desktop.
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import time

import pytest

from tests.uia_client import require_client

pytestmark = pytest.mark.windows

TITLE = "drishti-element-helper-probe"

# The probe is a window whose controls Windows *names*. The first version of this file
# used tkinter, and that made the test unable to prove what it claims: Tk 8.6 implements
# no MSAA and no UI Automation provider at all (no WM_GETOBJECT, no IAccessible in
# win/tkWinX.c or win/tkWinWindow.c), so every Tk widget is in the tree with a correct box
# and an empty Name, AutomationId and HelpText. A Tk window can never answer "Save" for
# any client, and a test that asked it to was measuring the toolkit, not the walk.
#
# This one is WinForms through PowerShell: the shipped Windows runtime, a real window in
# another process, and controls whose Text Windows publishes as the accessibility name.
APP = r'''
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$form = New-Object System.Windows.Forms.Form
$form.Text = 'drishti-element-helper-probe'
$form.Width = 320
$form.Height = 220
$form.StartPosition = 'Manual'
$form.Left = 240
$form.Top = 160

# Four controls are added before the button on purpose: the named control is the SIXTH
# child of the window. A walk that visits only the first four of a node's children - the
# claim this file answers - would return a table that reads as complete and does not hold
# "Save" at all.
foreach ($index in 1..4) {
    $earlier = New-Object System.Windows.Forms.Label
    $earlier.Text = "row $index"
    $earlier.Location = New-Object System.Drawing.Point(20, (10 * $index))
    $earlier.Width = 200
    $form.Controls.Add($earlier)
}

$button = New-Object System.Windows.Forms.Button
$button.Text = 'Save'
$button.Location = New-Object System.Drawing.Point(20, 60)
$button.Width = 120
$form.Controls.Add($button)

$field = New-Object System.Windows.Forms.TextBox
$field.Location = New-Object System.Drawing.Point(20, 100)
$field.Width = 200
$form.Controls.Add($field)

[void]$form.Show()
$form.Activate()
while ($true) {
    [System.Windows.Forms.Application]::DoEvents()
    Start-Sleep -Milliseconds 100
}
'''

# The same window as before this file was corrected, kept because it is now the case that
# matters most: a toolkit that publishes boxes and no words. It is the regression guard
# for the reader not inventing a name it was never given.
TK_APP = '''
import tkinter as tk
from tkinter import ttk

root = tk.Tk()
root.title("drishti-element-helper-probe")
root.geometry("320x180+240+160")
ttk.Button(root, text="Save").pack()
ttk.Entry(root).pack()
root.after(60000, root.destroy)
root.mainloop()
'''

# The Tk leg above cannot run on a machine whose Tcl/Tk is not usable, and that left the
# guard silent exactly where the runner needed it. This is the leg that does not need a
# toolkit: a real Win32 window, built by user32 in a child process, with one BUTTON that has
# no caption. The button was the first guess and it is not the nameless control: measured on
# run 50890569879, UIA publishes a captionless button's control id as its name, so it came
# back as "2001". What comes back with no name at all is the window's own client area, which
# is a real element of a real window and is not something built to suit the test. That is
# what the test asserts on.
NAMELESS_TITLE = "drishti-nameless-probe"

NAMELESS_APP = '''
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
BS_PUSHBUTTON = 0x00000000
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
    klass.lpszClassName = "DrishtiNamelessProbe"
    if not user32.RegisterClassW(ctypes.byref(klass)):
        raise SystemExit("RegisterClassW refused")

    hwnd = user32.CreateWindowExW(
        0, "DrishtiNamelessProbe", "drishti-nameless-probe", WS_OVERLAPPEDWINDOW,
        240, 160, 320, 180, None, None, hinstance, None,
    )
    if not hwnd:
        raise SystemExit("CreateWindowExW gave no window")

    # No caption, no AutomationId, no help text: the one control in this window has no name
    # for Windows to publish, which is the case the reader has to survive.
    user32.CreateWindowExW(0, "BUTTON", "", WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_PUSHBUTTON,
                           20, 40, 120, 32, hwnd, 2001, hinstance, None)

    user32.ShowWindow(hwnd, SW_SHOW)
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


main()
'''


def _window_exists(title: str) -> bool:
    """Whether a window with exactly this title is on the desktop yet."""
    return bool(ctypes.WinDLL("user32", use_last_error=True).FindWindowW(None, title))


def _child_says_no_tk(text: str) -> bool:
    """Whether the child's own words say this machine has no usable Tcl/Tk."""
    markers = (
        "No module named 'tkinter'",
        'No module named "tkinter"',
        "Can't find a usable tk.tcl",
        "Can't find a usable init.tcl",
        "TclError",
        "no display name",
        "couldn't connect to display",
    )
    return any(marker in text for marker in markers)


def _skip_no_desktop(what: str) -> None:
    pytest.skip(
        f"this machine has no Windows desktop, so what could not be proved here is {what}. "
        "The transport half - a helper that dies with a real native fault, the parent surviving it, "
        "the exit code, the restart and the next read - is proved on this machine by "
        "tests/test_element_helper.py"
    )


@pytest.fixture
def probe_window(tmp_path):
    """A real window in another process, whose controls Windows publishes names for."""
    import subprocess

    if sys.platform != "win32":
        _skip_no_desktop("that a real window's controls come back named through the helper")
    require_client()
    script = tmp_path / "helper_probe_window.ps1"
    script.write_text(APP, encoding="utf-8")
    process = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]
    )
    try:
        # Wait for the window rather than sleeping a guessed time: PowerShell has to load
        # two assemblies and WinForms has to create the handle before UIA can see it.
        from drishti.structure.reader import read_elements
        from drishti.structure.uia_win import UiaUnavailable

        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            try:
                if read_elements(title_contains=TITLE):
                    break
            except UiaUnavailable:
                pass
            time.sleep(0.5)
        yield
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover - a hung fixture
            process.kill()


@pytest.fixture
def tk_probe_window(tmp_path):
    """The toolkit that publishes boxes and no words: the case the reader must not invent for.

    When this machine's Tcl/Tk is not usable the child says so in its own words and the leg
    skips with that reason in the log. It does not fail - a missing toolkit is not a fault in
    the reader - and it does not pass either: the skip is reported, so the shard log says this
    leg did not run, and the native leg below is the one that ran the guard on that machine.
    """
    import subprocess

    if sys.platform != "win32":
        _skip_no_desktop("that a window whose toolkit publishes no names comes back as boxes with none")
    require_client()
    script = tmp_path / "helper_probe_window.py"
    script.write_text(TK_APP, encoding="utf-8")
    errors = (tmp_path / "helper_probe_window.err").open("wb")
    process = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
        [sys.executable, str(script)], stderr=errors
    )
    try:
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            if _window_exists(TITLE) or process.poll() is not None:
                break
            time.sleep(0.25)
        if not _window_exists(TITLE):
            errors.close()
            said = (tmp_path / "helper_probe_window.err").read_text(
                encoding="utf-8", errors="replace"
            )
            if _child_says_no_tk(said):
                last = said.strip().splitlines()[-1][:200] if said.strip() else "(it said nothing)"
                pytest.skip(
                    "this machine has no usable Tcl/Tk, so the toolkit that publishes boxes and no "
                    "words could not be opened here; the guard ran in its native leg instead "
                    "(test_a_native_control_with_no_name_comes_back_nameless_and_counted). The child "
                    f"said: {last}"
                )
            pytest.fail(
                "the Tk probe window never appeared and the child did not say Tcl/Tk was missing, "
                f"so this is a real failure of the probe; it said: {said[-400:] or '(nothing)'}"
            )
        yield
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover - a hung fixture
            process.kill()
        if not errors.closed:
            errors.close()


@pytest.fixture
def nameless_probe_window(tmp_path):
    """A real Win32 control with no name of its own, in a window another process owns."""
    import subprocess

    if sys.platform != "win32":
        _skip_no_desktop("that a control Windows gives no name comes back as a box with no words")
    require_client()
    script = tmp_path / "nameless_probe_window.py"
    script.write_text(NAMELESS_APP, encoding="utf-8")
    errors = (tmp_path / "nameless_probe_window.err").open("wb")
    process = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
        [sys.executable, str(script)], stderr=errors
    )
    try:
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            if _window_exists(NAMELESS_TITLE) or process.poll() is not None:
                break
            time.sleep(0.25)
        if not _window_exists(NAMELESS_TITLE):
            errors.close()
            said = (tmp_path / "nameless_probe_window.err").read_text(
                encoding="utf-8", errors="replace"
            )
            pytest.fail(
                "the nameless probe window never appeared on the desktop, so there was no control "
                f"to read; the probe process said: {said[-400:] or '(nothing)'}"
            )
        yield
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover - a hung fixture
            process.kill()
        if not errors.closed:
            errors.close()


def test_a_native_control_with_no_name_comes_back_nameless_and_counted(
    nameless_probe_window, tmp_path
) -> None:
    """A real element Windows gives no name is a box with no words, and it is counted.

    This is the leg that runs on a machine whose Tcl/Tk is dead, so the guard against the
    reader inventing a name has teeth there too.

    What Windows actually does, measured on run 50890569879: a BUTTON with no caption, no
    AutomationId and no help text does NOT come back nameless - UIA publishes its control id
    as the name, "2001" in this window, which is the same thing it does for a button whose
    caption is a symbol. So a captionless button is not a control with an empty name, and
    claiming it as one would be the mistake this file exists to avoid. What is genuinely
    nameless in a real Win32 window is the window's own client area: the walk returns it with
    a box and no name at all, and the reader counts it. That is what this leg asserts on -
    that such an element comes back with a box and no words, that the reader's own count of
    nameless controls matches the table it returned, and that no element carries a name
    assembled from its class, its role or the window it sits in.

    The print names every element and its role, so the next reader can see which one it was
    rather than trusting this docstring.
    """
    from drishti.structure.elements import tree_from_json
    from drishti.structure.reader_process import ProcessReader

    dumped = tmp_path / "nameless.json"
    reader = ProcessReader()
    try:
        summary = reader.dump(str(dumped), NAMELESS_TITLE)
    finally:
        reader.close()

    found = tree_from_json(json.loads(dumped.read_text(encoding="utf-8")))
    names = [element.name for element in found]
    table = [(element.role, element.name) for element in found]
    print(
        f"\nnative nameless table: {len(found)} elements, unnamed {summary['unnamed']}, "
        f"table {table[:12]}"
    )
    assert found, "the nameless probe window produced no elements at all"
    assert names[0] == NAMELESS_TITLE, f"the window itself is not named: {names[:5]}"

    nameless = [element for element in found if not element.name]
    assert nameless, (
        "every element in the table had a name, so the control with no caption was either "
        f"missed or given one: {names[:12]}"
    )
    assert all(element.rect is not None for element in nameless), (
        "a control with no name came back with no box either, so nothing could act on it: "
        f"{[(element.role, element.rect) for element in nameless]}"
    )
    assert summary["unnamed"] == len(nameless), (
        "the reader's count of nameless controls does not match the table it returned: "
        f"{summary['unnamed']} against {len(nameless)}"
    )

    inventions = {"button", "push button", "unnamed", "unknown", "control", NAMELESS_TITLE}
    for element in found:
        assert (element.name or "").strip().lower() not in inventions - {NAMELESS_TITLE}, (
            f"the reader gave a nameless control a name of its own making: {element.name!r}"
        )


def test_a_toolkit_that_publishes_no_names_is_a_table_of_boxes_and_the_reader_counts_them(
    tk_probe_window, tmp_path
) -> None:
    """Tk 8.6 names nothing, and the reader says how many controls it could not name.

    This is not a claim that the walk works on Tk - it cannot, for any client, because Tk
    8.6 has no accessibility provider to walk. It is the guard on the other half: the
    reader reports the boxes it found and counts the ones with no words, instead of
    inventing a name or letting the caller conclude the control is not on the screen.
    A future Tk that names its widgets (TIP 733 puts MSAA in Tk 9.1) passes this too, and
    the printed table says which toolkit the runner actually had.

    The walk is asked for through the dump and not through `read_elements`, because the
    window lookup runs in the helper on Windows - `tests/test_uia_runs_in_the_helper.py`
    pins that refusal - and the dump is the call that carries the reader's own count of
    nameless controls back across that boundary. `read_elements` returns the table and not
    the number, so this test would otherwise have had to drop the count or keep the walk in
    this process, and the in-process walk is the call that faulted the Windows lane.
    """
    from drishti.structure.elements import tree_from_json
    from drishti.structure.reader_process import ProcessReader

    dumped = tmp_path / "tk.json"
    reader = ProcessReader()
    try:
        summary = reader.dump(str(dumped), TITLE)
    finally:
        reader.close()

    found = tree_from_json(json.loads(dumped.read_text(encoding="utf-8")))
    names = [element.name for element in found]
    print(f"\nTk's table: {len(found)} elements, names {names[:12]}, unnamed {summary['unnamed']}")
    assert found, "the Tk probe window produced no elements at all"
    assert names[0] == TITLE, f"the window itself is not named: {names[:5]}"
    assert summary["unnamed"] == sum(1 for element in found if not element.name), (
        "the reader's count of nameless controls does not match the table it returned"
    )


def test_the_real_walk_comes_back_through_the_helper(probe_window) -> None:
    """The table the helper returns is the table the in-process reader returned."""
    if sys.platform != "win32":
        pytest.skip(
            "this machine has no Windows desktop, so what could not be proved here is that the real "
            "UI Automation walk of another program's window survives the helper boundary and that the "
            "helper is per-monitor DPI aware. The transport half - a helper that dies with a real native "
            "fault, the parent surviving it, the exit code, the restart and the next read - is proved on "
            "this machine by tests/test_element_helper.py"
        )
    from drishti.structure.reader import close_shared, read_elements
    from drishti.structure.reader_process import ProcessReader

    try:
        found = read_elements(title_contains=TITLE)
        assert found, "the probe window produced no elements through the helper"
        # Save is the sixth child of that window, so this line is also the answer to
        # "does the walk see past the fourth child": a table that stopped at four would
        # read as complete and hold no Save.
        assert any(element.name == "Save" for element in found), [e.name for e in found]
        assert [element.name for element in found].count("Save") == 1, [e.name for e in found]
        assert all(element.rect is not None for element in found if element.role == "button")

        # The helper's own DPI awareness, which decides whether those rectangles are in the
        # space the pointer uses. An unaware helper is silently off by the scale factor.
        reader = ProcessReader()
        try:
            ping = reader.ping()
        finally:
            reader.close()
        assert ping.get("dpi_error") in (None, ""), ping
        assert ping.get("dpi") == 2, f"the helper is not per-monitor DPI aware: {ping.get('dpi')}"
    finally:
        close_shared()


def test_a_fault_in_the_real_helper_is_survived_with_its_exit_code(probe_window) -> None:
    """Fault the real helper on purpose, then read the same window again.

    The seam is the environment variable `win_helper` documents: it makes the first read
    die with a genuine access violation inside the helper, which is the fault this whole
    change exists for. What is asserted is the parent's behaviour, not the helper's.
    """
    if sys.platform != "win32":
        pytest.skip(
            "this machine has no Windows desktop, so what could not be proved here is that a real "
            "access violation inside the real helper leaves the parent alive, with the exit code, and "
            "that the next read through a fresh helper returns the window's elements. The transport "
            "half is proved on this machine by tests/test_element_helper.py"
        )
    from drishti.structure.reader_process import ProcessReader, ReaderDied
    from drishti.structure.win_helper import FAULT_ENV

    import subprocess

    deaths: list[dict[str, object]] = []
    count = 0

    def spawn(*args, **kwargs):
        nonlocal count
        count += 1
        env = {**os.environ, **(kwargs.pop("env", None) or {})}
        env.pop(FAULT_ENV, None)
        if count == 2:
            env[FAULT_ENV] = "access-violation"
        return subprocess.Popen(*args, env=env, **kwargs)

    reader = ProcessReader(on_death=deaths.append, spawn=spawn)
    try:
        found = reader.read(reader.window(TITLE))
        assert found, "the probe window produced no elements before the fault"

        # Only a new subprocess can inherit the fault setting. Deliberately
        # replace the healthy child, then let the same reader recover by itself.
        reader.close()
        with pytest.raises(ReaderDied) as died:
            reader.read(reader.window(TITLE))
        assert died.value.exit_code in (0xC0000005, -1073741819), died.value.exit_code
        assert "access violation" in str(died.value)
        assert deaths and deaths[0]["exit_code"] == died.value.exit_code

        # The next step still runs, through a helper started after the death.
        again = reader.read(reader.window(TITLE))
        assert again, "the read after the death returned nothing"
        assert any(element.name == "Save" for element in again), [e.name for e in again]
        assert reader.starts == 3, "expected the original, faulted and recovered helpers"
    finally:
        reader.close()
