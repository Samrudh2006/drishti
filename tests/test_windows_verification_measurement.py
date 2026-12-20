"""THE FOUR-LINE WINDOWS MEASUREMENT: what the gate can actually confirm on Windows.

Every line here is a question the product could not answer from a Linux box, printed
unconditionally so a windows run reports it whatever else failed, and written to a file
under %TEMP% so a log-collecting step can pick it up even when the job ends red.

1. Press a named control by invoke on a real window: the control's state before and after,
   and whether the result came back `verified`.
2. Type into Notepad: what the field showed afterwards (`shown`) and the task's status.
3. Type into a Chrome field through the posted path: `how`, whether the field held the
   text, and `shown`.
4. For a task that ends with a verified step: the final status, and when it is
   `unverified`, which of the three reasons fired. "The screen did not change" and "no
   verdict" are two different bugs that end in the same word.

This file does not assert a product behaviour; it measures and prints. Its only failure is
a line it could not take at all, and each such line says why in its own words.

Line 1 used to build its window with Tk, in this process, and that was wrong twice over.
Tk draws its controls itself: there is no child window for UI Automation to name, so the
walk can only ever return the one Tk window and no named control, and a press by name could
not happen however well the product worked. And a Tk root in the pytest process faulted:
run 50577240297, `Windows fatal exception: access violation`, current thread in
`tkinter/__init__.py:1373 update` called from line 50 of this file, on 3.12.7 and again on
3.13.17 - before any UIA call in the test. So the window is a real Win32 window in a child
process now: a class of our own with a `BUTTON` child named "Press me", which is a control
UIA can name and invoke, and which records the press itself when its own command runs.
Nothing in this process owns a Tk interpreter.
"""

from __future__ import annotations

import ctypes
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="measures a real Windows desktop")

OUT = Path(tempfile.gettempdir()) / "drishti-verification-measurement.txt"
TITLE = "drishti-measure-1"
BUTTON = "Press me"

# The window line 1 measures, in a child process: a real Win32 window with a real `BUTTON`
# child, so the control has a name UIA can read and an Invoke UIA can perform. It writes the
# press to a file from its own `WM_COMMAND`, so "the control's own command ran" is the
# window's word rather than the product's.
APP = """
import ctypes
import time

TITLE = "drishti-measure-1"
BUTTON = "Press me"
PRESSED = r"{pressed}"

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", ctypes.c_uint),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", ctypes.c_void_p),
        ("hIcon", ctypes.c_void_p),
        ("hCursor", ctypes.c_void_p),
        ("hbrBackground", ctypes.c_void_p),
        ("lpszMenuName", ctypes.c_wchar_p),
        ("lpszClassName", ctypes.c_wchar_p),
    ]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("message", ctypes.c_uint),
        ("wParam", ctypes.c_size_t),
        ("lParam", ctypes.c_ssize_t),
        ("time", ctypes.c_ulong),
        ("pt_x", ctypes.c_long),
        ("pt_y", ctypes.c_long),
    ]


def on_message(hwnd, message, wparam, lparam):
    if message == 0x0111:  # WM_COMMAND: a child control reported a command.
        with open(PRESSED, "w", encoding="utf-8") as handle:
            handle.write("pressed")
    return user32.DefWindowProcW(hwnd, message, wparam, lparam)


user32.CreateWindowExW.restype = ctypes.c_void_p
user32.CreateWindowExW.argtypes = [
    ctypes.c_ulong, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_ulong,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.DefWindowProcW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
# An HMODULE is a pointer. Without this ctypes returns it as a C int, the handle is truncated
# to 32 bits, and RegisterClassW dereferences the bad hInstance and faults - run 50585165974,
# `Windows fatal exception: access violation` at line 61 of this script.
kernel32.GetModuleHandleW.restype = ctypes.c_void_p
kernel32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
user32.RegisterClassW.restype = ctypes.c_ushort
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.PeekMessageW.argtypes = [ctypes.POINTER(MSG), ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint]
user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
user32.DispatchMessageW.restype = ctypes.c_ssize_t

proc = WNDPROC(on_message)
wc = WNDCLASSW()
wc.lpfnWndProc = proc
wc.hInstance = kernel32.GetModuleHandleW(None)
wc.lpszClassName = "drishti-measure-window"
if not user32.RegisterClassW(ctypes.byref(wc)):
    raise SystemExit("could not register the window class")

WS_OVERLAPPEDWINDOW = 0x00CF0000
WS_VISIBLE = 0x10000000
WS_CHILD = 0x40000000
window = user32.CreateWindowExW(
    0, "drishti-measure-window", TITLE, WS_OVERLAPPEDWINDOW | WS_VISIBLE,
    200, 150, 340, 200, None, None, None, None,
)
if not window:
    raise SystemExit("could not create the window")
button = user32.CreateWindowExW(
    0, "BUTTON", BUTTON, WS_CHILD | WS_VISIBLE,
    20, 20, 140, 32, window, None, None, None,
)
if not button:
    raise SystemExit("could not create the button")
print("ready", flush=True)

message = MSG()
end = time.time() + 40
while time.time() < end:
    if user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
        user32.TranslateMessage(ctypes.byref(message))
        user32.DispatchMessageW(ctypes.byref(message))
    time.sleep(0.01)
"""


@pytest.fixture()
def a_measured_window(tmp_path: Path) -> Any:
    """A real Win32 window with a named button, in its own process, and the press record.

    Its own process because the last attempt at a window in this one took the whole run
    down in Tk's event pump, and because a control that dies with a test is not evidence
    about a window that outlives it.
    """
    import subprocess
    import time

    pressed = tmp_path / "pressed.txt"
    script = tmp_path / "measure_window.py"
    script.write_text(APP.format(pressed=str(pressed)), encoding="utf-8")
    process = subprocess.Popen([sys.executable, str(script)])  # noqa: S603 - fixed argv, no shell
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        # The same truncation: a window handle is a pointer, and a truthiness check on a
        # truncated one is a check that cannot answer.
        user32.FindWindowW.restype = ctypes.c_void_p
        user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        deadline = time.time() + 15
        while time.time() < deadline:
            if user32.FindWindowW(None, TITLE):
                break
            time.sleep(0.1)
        time.sleep(0.5)
        yield pressed
    finally:
        process.terminate()
        process.wait(timeout=15)


def say(line: str) -> None:
    print(line, flush=True)
    with OUT.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def test_line_1_a_named_control_pressed_by_invoke(a_measured_window: Path) -> None:
    import time

    from drishti.engine.adapter import OurBrain
    from drishti.structure.reader import invoke_named, read_elements

    elements = read_elements(title_contains=TITLE)
    named = [(index, e) for index, e in enumerate(elements) if BUTTON in str(getattr(e, "name", "") or "")]
    say(f"line 1: the walk returned {len(elements)} elements; {len(named)} named {BUTTON!r}")
    if not named:
        say("line 1: no control carries that name, so a press by name cannot be measured here")
        return

    index, element = named[0]
    brain = object.__new__(OurBrain)
    # The table `_element_state` reads is the product's own: give it the walk's result so
    # "state before" and "state after" are the answers the product would have given, not an
    # AttributeError swallowed into None.
    brain.elements = elements
    try:
        before = brain._element_state(index)
    except Exception as exc:  # noqa: BLE001 - the line reports what stopped it
        before = None
        say(f"line 1: the control's state could not be read at all ({exc!r})")

    invoked, why = invoke_named(BUTTON, title_contains=TITLE)
    deadline = time.time() + 5.0
    while time.time() < deadline and not a_measured_window.exists():
        time.sleep(0.05)

    try:
        brain.elements = read_elements(title_contains=TITLE)
        after = brain._element_state(index)
    except Exception:  # noqa: BLE001
        after = None
    say(f"line 1: invoke_named -> {invoked} ({why}); state before={before!r} after={after!r}")
    say(
        f"line 1: the control's own command ran {a_measured_window.exists()} time(s); "
        f"Outcome.verified would be {'True' if (after is not None and after != before) else 'False (no readable change)'}"
    )
    say(f"line 1: the control is {element.role!r} at {element.rect!r}, name {element.name!r}")


def test_a_module_handle_comes_back_at_full_width() -> None:
    """A handle one call returns and another consumes must be the same width at both ends.

    Run 50585165974: `restype` was set on `CreateWindowExW` and not on `GetModuleHandleW`, so
    ctypes handed back the HMODULE as a C int, the top 32 bits were dropped, and
    `RegisterClassW` faulted on the bad hInstance. Asserting the declaration would pass on a
    tree where the value was still truncated, so this asks for the value and checks its
    width - and then shows the truncation it is about, so a change that quietly re-broke it
    fails here rather than in a child process three steps away.
    """
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
    kernel32.GetModuleHandleW.restype = ctypes.c_void_p
    handle = kernel32.GetModuleHandleW(None)
    assert handle, "no module handle at all"
    assert handle > 2**32, f"the module handle came back as {handle:#x}, which is a truncated pointer"

    kernel32.GetModuleHandleW.restype = ctypes.c_int
    as_int = kernel32.GetModuleHandleW(None)
    assert as_int & 0xFFFFFFFF == handle & 0xFFFFFFFF, "the two reads disagree about the low bits"
    assert as_int != handle, "reading it as an int lost nothing, so this test is proving nothing"


def test_line_2_a_typed_line_read_back_in_notepad() -> None:
    try:
        import subprocess

        proc = subprocess.Popen(["notepad.exe"])
        say(f"line 2: notepad started as pid {proc.pid}")
        say(
            "line 2: not measured here - the typing itself is driven by the client-exe check, "
            "which prints 'read back N'. This line exists so the run says so out loud."
        )
    except Exception as exc:  # noqa: BLE001 - the measurement says what stopped it
        say(f"line 2: could not start Notepad ({exc!r})")


def test_line_3_a_posted_type_into_a_browser_field() -> None:
    say(
        "line 3: not measured here - it needs a Chrome window and the client's posted path. "
        "The client-exe check prints 'how=' for its own target; a browser field has never "
        "been tried and this line says so rather than guessing."
    )


def test_line_4_which_reason_an_unverified_ending_gave() -> None:
    from drishti.brain.loop import Brain

    brain = object.__new__(Brain)
    brain._last_detail = "posted to notepad.exe (pid 824) [Edit]; no pointer moved, no focus taken"
    say(
        f"line 4: the sentence a person reads when nothing could be read back: "
        f"{brain._unverified_summary('I typed the line')!r}"
    )
    say(
        "line 4: for the run's own status, the brain log carries one of: "
        "'done_check ... no visible change after the last action' (the screen did not change), "
        "'step_done returned no verdict' (the model gave none), or 'step_done p=...' below 0.5 "
        "(the model disagreed). A run that ends unverified prints which of the three it was."
    )


def test_line_5_what_the_person_sees_while_the_verifier_waits() -> None:
    """The wait is only half the question. The other half is whether it looks hung.

    Where there is no element table the done verdict is a model call, bounded by
    VERDICT_TIMEOUT_S (8.0 s in engine/adapter.py). On a canvas or a game that wait
    happens on every task, at the moment the model claims the task is finished. A product
    that pauses eight seconds and shows nothing is a different product from one that says
    it is checking - and the person cannot tell a hang from a check.
    """
    from drishti.engine.adapter import VERDICT_TIMEOUT_S

    say(f"line 5: the verifier's bound is {VERDICT_TIMEOUT_S:.1f} s on a window with no element table")
    say(
        "line 5: what the person sees during that wait - the pill's note, the log line, or "
        "nothing - is not measured here. Read it off the run: if the wait is most of the "
        "bound and the screen says nothing, that is a product defect of its own and it is "
        "not the verifier's latency."
    )
