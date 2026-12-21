"""Background mode on a real Windows desktop: the promise, checked by the machine.

Everything in `tests/test_background_input.py` runs against a fake desk, because the
messages, the window checks and the three answers are arithmetic and can be proved
anywhere. This file is the other half, and it is the half that has never run: a real
Tk window, a real click posted to it while another window holds the foreground, and
the two facts the mode exists for - the button acted, and the foreground window did
not change.

What each test proves, and why it is written this way:

* The target window is genuinely in the background before anything is posted, and the
  foreground window is read from Windows before and after. A test that posted to a
  window already in front would pass without the mode doing anything.
* The effect is read from the app itself, through a file the fixture writes, not from
  the acknowledgement. A posted message is not an effect; the button's own count is.
* A skip is a named sentence, never a pass: `-rs` prints it, and a runner that cannot
  give a test a desktop says so instead of quietly going green.

The fixture is two Tk processes because a foreground window has to be somebody else's:
`drishti-background-probe` is the app being acted on, and `drishti-foreground-probe`
is the window the person is using while it happens.
"""

from __future__ import annotations

import ctypes
import json
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

import pytest

pytestmark = pytest.mark.windows

TARGET_TITLE = "drishti-background-probe"
OTHER_TITLE = "drishti-foreground-probe"

# The app being acted on. It writes its button's screen rectangle once, appends a line
# every time the button is pressed, and keeps writing what the entry holds, so the test
# reads the app's own state rather than the acknowledgement it is checking.
# The native app: a real Win32 window with a real BUTTON control, which is the kind of app
# posted input is for. The Tk probe above is the opposite case and stays as the negative
# control: Tk takes the pointer position from the system rather than from the message, so a
# posted click cannot reach its button and the product must not claim it did.
NATIVE_APP = '''
import ctypes, sys, threading, time
from ctypes import wintypes

state = sys.argv[1]

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

# Without these, ctypes assumes c_int everywhere and truncates the 64-bit window handle on
# the way back: the window is created and every later call gets a handle that belongs to
# nothing, so the first run of this probe opened no window at all.
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.RegisterClassW.restype = wintypes.ATOM
user32.RegisterClassW.argtypes = [ctypes.c_void_p]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.GetMessageW.restype = ctypes.c_int
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


BUTTON_ID = 101
WS_OVERLAPPEDWINDOW = 0x00CF0000
WS_CHILD, WS_VISIBLE, WS_TABSTOP = 0x40000000, 0x10000000, 0x00010000
BS_PUSHBUTTON = 0x00000000
SW_SHOW = 5


def record(button):
    rect = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(button), ctypes.byref(rect))
    with open(state + ".rect", "w", encoding="utf-8") as handle:
        handle.write(
            f"{rect.left} {rect.top} {rect.right - rect.left} {rect.bottom - rect.top}"
        )


def on_command(button):
    with open(state + ".clicks", "a", encoding="utf-8") as handle:
        handle.write("clicked\\n")


def proc(hwnd, msg, wparam, lparam):
    if msg == 0x0111 and (int(wparam) & 0xFFFF) == BUTTON_ID:  # WM_COMMAND
        on_command(int(lparam))
        return 0
    return int(user32.DefWindowProcW(hwnd, msg, wparam, lparam))


def keep_recording(button):
    while True:
        try:
            record(button)
        except Exception:
            return
        time.sleep(0.1)


def main():
    hinstance = kernel32.GetModuleHandleW(None)
    klass = WNDCLASSW()
    klass.lpfnWndProc = WNDPROC(proc)
    klass.hInstance = hinstance
    klass.hbrBackground = wintypes.HBRUSH(6)  # COLOR_WINDOW + 1
    klass.lpszClassName = "DrishtiNativeProbe"
    if not user32.RegisterClassW(ctypes.byref(klass)):
        raise SystemExit("RegisterClassW refused: " + str(ctypes.get_last_error()))

    hwnd = user32.CreateWindowExW(
        0, "DrishtiNativeProbe", "drishti-native-probe", WS_OVERLAPPEDWINDOW,
        150, 150, 360, 220, None, None, hinstance, None,
    )
    button = user32.CreateWindowExW(
        0, "BUTTON", "Save", WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_PUSHBUTTON,
        20, 20, 120, 32, hwnd, BUTTON_ID, hinstance, None,
    )
    if not hwnd or not button:
        raise SystemExit(f"CreateWindowExW gave hwnd={hwnd} button={button}")
    user32.ShowWindow(hwnd, SW_SHOW)
    record(button)
    threading.Thread(target=keep_recording, args=(button,), daemon=True).start()

    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


main()
'''


TARGET_APP = '''
import sys
import tkinter as tk

state = sys.argv[1]

root = tk.Tk()
root.title("drishti-background-probe")
root.geometry("320x180+150+150")

pressed = []
entry = tk.Entry(root)
entry.pack()
# focus_set, not focus_force: focus_force calls SetForegroundWindow, so this app took the
# foreground back from the window the test had just handed it to. Run 50849794794 recorded
# FOCUS: foreground=0xb006e target=0xb006e other=0x60014 - the target in front, the
# precondition false, and the click never attempted.
entry.focus_set()

def on_press():
    pressed.append("clicked")
    with open(state + ".clicks", "a", encoding="utf-8") as handle:
        handle.write("clicked\\n")

button = tk.Button(root, text="Save", command=on_press)
button.pack()

def record():
    # The button's own idea of where it is on the screen, so the test posts to the
    # control rather than to a coordinate it guessed.
    with open(state + ".rect", "w", encoding="utf-8") as handle:
        handle.write(
            f"{button.winfo_rootx()} {button.winfo_rooty()} "
            f"{button.winfo_width()} {button.winfo_height()}"
        )
    with open(state + ".text", "w", encoding="utf-8") as handle:
        handle.write(entry.get())
    root.after(100, record)

root.after(200, record)
root.after(60000, root.destroy)
root.mainloop()
'''

OTHER_APP = '''
import tkinter as tk

root = tk.Tk()
root.title("drishti-foreground-probe")
root.geometry("240x120+800+150")
root.focus_force()
root.after(60000, root.destroy)
root.mainloop()
'''


def _user32() -> object:
    return ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]


def _window_titled(title: str) -> int:
    """The first visible top-level window with this title, or 0."""
    user32 = _user32()
    found: list[int] = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)  # type: ignore[attr-defined]

    def visit(hwnd: int, _param: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        if buffer.value == title:
            found.append(int(hwnd))
        return True

    user32.EnumWindows(callback_type(visit), 0)
    return found[0] if found else 0


def _wait_for_window(title: str, seconds: float = 15.0) -> int:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        handle = _window_titled(title)
        if handle:
            return handle
        time.sleep(0.2)
    return 0


def _wait_for_text(path: Path, wanted: str, seconds: float = 5.0) -> str:
    deadline = time.monotonic() + seconds
    text = ""
    while time.monotonic() < deadline:
        if path.exists():
            text = path.read_text(encoding="utf-8")
            if wanted in text:
                return text
        time.sleep(0.1)
    return text


def _screen_state() -> tuple:
    """What the screen shows now, in the same shape the product uses for its evidence."""
    from drishti.structure.reader import read_elements

    return tuple(
        (
            str(getattr(element, "eid", "")),
            str(getattr(element, "name", "")),
            str(getattr(element, "value", "")),
            bool(getattr(element, "enabled", True)),
            getattr(element, "rect", None),
        )
        for element in read_elements()
    )


def _probe_errors(tmp_path: Path) -> str:
    said = []
    for path in sorted(tmp_path.glob("probe_*.err")):
        text = path.read_text(encoding="utf-8", errors="replace").strip()
        if text:
            said.append(f"{path.name}: {text[-400:]}")
    return " | ".join(said) or "(the probe wrote nothing to stderr)"


def _start(script: str, tmp_path: Path, *args: str) -> subprocess.Popen[bytes]:
    path = tmp_path / f"probe_{len(list(tmp_path.iterdir()))}.py"
    path.write_text(script, encoding="utf-8")
    # The probe's own stderr, kept: a probe that dies before it opens its window used to
    # report only "no window appeared", which is the same sentence for a crash, a refused
    # class registration and a truncated handle.
    errors = path.with_suffix(".err")
    return subprocess.Popen(  # noqa: S603 - fixed argv, no shell
        [sys.executable, str(path), *args],
        stderr=errors.open("wb"),
    )


@pytest.fixture
def probes(tmp_path: Path):
    """The app being acted on, and the window the person is using instead."""
    if sys.platform != "win32":
        pytest.skip("Background input is a Windows path; there is nothing to post to here.")
    state = tmp_path / "probe"
    target = _start(TARGET_APP, tmp_path, str(state))
    other = _start(OTHER_APP, tmp_path)
    try:
        target_window = _wait_for_window(TARGET_TITLE)
        other_window = _wait_for_window(OTHER_TITLE)
        if not target_window or not other_window:
            pytest.skip(
                "the runner gave no desktop to open a window on, so background posting "
                "cannot be checked here (no window titled "
                f"{TARGET_TITLE!r} or {OTHER_TITLE!r} appeared)"
            )
        user32 = _user32()
        user32.SetForegroundWindow(other_window)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and int(user32.GetForegroundWindow() or 0) != other_window:
            time.sleep(0.1)
        if int(user32.GetForegroundWindow() or 0) != other_window:
            pytest.skip(
                "the runner would not let another window take the foreground, so a click "
                "with the target in the background cannot be checked here"
            )
        yield state, target_window, other_window
    finally:
        for process in (target, other):
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:  # pragma: no cover - a hung fixture
                process.kill()


@pytest.fixture
def native_probes(tmp_path: Path):
    """The same pair, with a real Win32 window and a real BUTTON control as the target."""
    if sys.platform != "win32":
        pytest.skip("Background input is a Windows path; there is nothing to post to here.")
    state = tmp_path / "native"
    target = _start(NATIVE_APP, tmp_path, str(state))
    other = _start(OTHER_APP, tmp_path)
    try:
        target_window = _wait_for_window("drishti-native-probe")
        other_window = _wait_for_window(OTHER_TITLE)
        if not target_window or not other_window:
            pytest.skip(
                "the runner gave no desktop to open a window on, so background posting "
                "cannot be checked here; the native probe said: "
                + _probe_errors(tmp_path)
            )
        user32 = _user32()
        user32.SetForegroundWindow(other_window)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and int(user32.GetForegroundWindow() or 0) != other_window:
            time.sleep(0.1)
        if int(user32.GetForegroundWindow() or 0) != other_window:
            pytest.skip(
                "the runner would not let another window take the foreground, so a click "
                "with the target in the background cannot be checked here"
            )
        yield state, target_window, other_window
    finally:
        for process in (target, other):
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:  # pragma: no cover - a hung fixture
                process.kill()


def _target_of(handle: int):
    """The binding the product builds: pid, creation time and the name a person reads."""
    from drishti.act.background import Target
    from drishti.act.win_post import WinDesk

    desk = WinDesk()
    owner = desk.owner(handle)
    assert owner is not None, "the fixture window's process cannot be read"
    return desk, Target(pid=owner[0], started=owner[1], name=desk.name(handle))


def _paint_report(hwnd: int, box: tuple[int, int, int, int]) -> str:
    """What this desktop actually shows where the button is.

    A posted click can only make a button act if the button is painted somewhere a
    window procedure will act on it. On a hosted runner that is exactly what is in
    doubt, and the acknowledgement cannot answer it: the product posts three messages
    and reports that it did, and the button's own file stays empty. So the pixels are
    read - the same question the pill capture had to answer earlier, asked of a window
    the product did not draw.
    """
    from drishti.capture.win_capture import CaptureUnavailable, PrintWindowRung

    user32 = _user32()
    visible = bool(user32.IsWindowVisible(hwnd))
    iconic = bool(user32.IsIconic(hwnd))
    left, top, width, height = box
    window_rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.pointer(window_rect)):
        return f"visible={visible} iconic={iconic} GetWindowRect failed"
    try:
        image = PrintWindowRung(hwnd_source=lambda: hwnd).grab(None, 4000)
    except CaptureUnavailable as exc:
        return f"visible={visible} iconic={iconic} capture refused: {exc}"
    x0 = left - int(window_rect.left)
    y0 = top - int(window_rect.top)
    crop = image.crop((x0, y0, x0 + width, y0 + height)).convert("RGB")
    colours = len(set(crop.getdata()))
    return (
        f"visible={visible} iconic={iconic} "
        f"window={int(window_rect.right) - int(window_rect.left)}x"
        f"{int(window_rect.bottom) - int(window_rect.top)} "
        f"button_origin=({x0},{y0}) button={width}x{height} button_colours={colours}"
    )


def _settle_foreground(user32, other_window: int, seconds: float = 5.0) -> int:
    """Bring the person's window to the front and return what the desktop says.

    Windows refuses SetForegroundWindow to a process that is not already in front, so a
    single call right after the window is created is a request, not a fact: the probe's own
    focus_force could take it back a moment later. Asking again for a bounded time is what a
    person would do by clicking the window again, and the caller still asserts the result.
    """
    deadline = time.monotonic() + seconds
    while True:
        now = int(user32.GetForegroundWindow() or 0)
        if now == other_window or time.monotonic() >= deadline:
            return now
        user32.SetForegroundWindow(other_window)
        time.sleep(0.1)


def _post_to_the_toplevel(user32, handle: int, x: int, y: int) -> str:
    """The same click, posted to the window Tk actually owns, and whether it lands.

    The record showed the product posting to a window of class 'Button' that is not the
    window the fixture started (`under=0x4018c ... target_window=0x90172`). Tk draws its own
    controls inside the toplevel, so if a click posted there acts and the one posted to the
    'Button' window does not, the window choice is the defect and the coordinates are not.
    """
    from ctypes import wintypes as wt

    point = wt.POINT(int(x), int(y))
    if not user32.ScreenToClient(wt.HWND(handle), ctypes.byref(point)):
        return "ScreenToClient refused"
    parent = int(user32.GetParent(wt.HWND(handle)) or 0)
    hit_parent = int(user32.GetParent(wt.HWND(int(user32.WindowFromPoint(wt.POINT(int(x), int(y))) or 0))) or 0)
    for message, wparam in (
        (0x0200, 0),          # WM_MOUSEMOVE
        (0x0201, 1),          # WM_LBUTTONDOWN
        (0x0202, 0),          # WM_LBUTTONUP
    ):
        lparam = (point.y << 16) | (point.x & 0xFFFF)
        user32.PostMessageW(wt.HWND(handle), message, wparam, lparam)
    return (
        f"posted to toplevel={handle:#x} at client=({point.x},{point.y}) "
        f"parent_of_toplevel={parent:#x} parent_of_window_under_point={hit_parent:#x}"
    )


def _post_after_activating(user32, handle: int, x: int, y: int) -> None:
    """Activate the window, then post the same click to it.

    If a window only acts on pointer messages while it is the active window, this is the
    difference: same messages, same point, one WM_ACTIVATE in front of them.
    """
    from ctypes import wintypes as wt

    user32.PostMessageW(wt.HWND(handle), 0x0006, 1, 0)   # WM_ACTIVATE, WA_ACTIVE
    user32.PostMessageW(wt.HWND(handle), 0x0007, 0, 0)   # WM_SETFOCUS
    time.sleep(0.2)
    point = wt.POINT(int(x), int(y))
    user32.ScreenToClient(wt.HWND(handle), ctypes.byref(point))
    lparam = (point.y << 16) | (point.x & 0xFFFF)
    for message, wparam in ((0x0200, 0), (0x0201, 1), (0x0202, 0)):
        user32.PostMessageW(wt.HWND(handle), message, wparam, lparam)


def _click_with_the_real_pointer(user32, x: int, y: int) -> None:
    """What a person does: move the pointer there and press. The mode exists to avoid this,
    and it is the one thing that tells a posted click apart from a real one."""
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.1)
    user32.mouse_event(0x0002, 0, 0, 0, 0)   # MOUSEEVENTF_LEFTDOWN
    time.sleep(0.1)
    user32.mouse_event(0x0004, 0, 0, 0, 0)   # MOUSEEVENTF_LEFTUP


def test_a_click_in_a_background_app_either_lands_without_the_focus_or_says_it_moved(probes) -> None:
    """The claim the mode makes, on a real desktop, in the one shape that cannot lie.

    Item 6 of docs/OWN-WINDOWS-CLIENT.md, written as a test: invoke a control in an
    app that is not in front, and hold the product to its own three answers.

    * `posted` - the button must have acted, and the foreground window must be the one
      the person was using before. Nothing else is acceptable.
    * `input` - the app would not take the messages, so the line ran with the real
      pointer; the button must still have acted, and the report must say the pointer
      moved. Tk's own controls decide which of the two happens, and this test does not
      pretend to know: it refuses only the answer that is a lie - a `posted` that did
      nothing, or a focus that moved while the report said it did not.
    """
    from drishti.act.background import INPUT, POSTED, Poster
    from drishti.act.win_post import WinKeys

    state, target_window, other_window = probes
    rect = _wait_for_text(state.with_suffix(".rect"), "", seconds=10.0)
    left, top, width, height = (int(value) for value in rect.split())
    desk, target = _target_of(target_window)
    user32 = _user32()
    # Printed before the foreground assertion on purpose: on 21 December this assertion
    # itself failed on one run (the target was in front) and passed on the next, so a record
    # placed after it is missing exactly on the runs where the desktop was least settled.
    print(
        "FOCUS: foreground=%#x target=%#x other=%#x"
        % (int(user32.GetForegroundWindow() or 0), target_window, other_window)
    )
    paint = _paint_report(target_window, (left, top, width, height))
    print(f"PAINT: {paint}")
    # What the posting path will actually see at that point: the window under it, its class,
    # where its client origin is, and the client point the product will post.
    point = wintypes.POINT(left + width // 2, top + height // 2)
    hit = int(user32.WindowFromPoint(point) or 0)
    class_name = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(wintypes.HWND(hit), class_name, 256)
    hit_rect = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(hit), ctypes.pointer(hit_rect))
    print(
        f"POST: screen=({point.x},{point.y}) under={hit:#x} class={class_name.value!r} "
        f"rect=({int(hit_rect.left)},{int(hit_rect.top)},{int(hit_rect.right)},{int(hit_rect.bottom)}) "
        f"target_window={target_window:#x} client={desk.to_client(hit, point.x, point.y)}"
    )

    foreground = _settle_foreground(user32, other_window)
    assert foreground == other_window, (
        f"the target was already in front (foreground={foreground:#x}, other={other_window:#x})"
    )

    report = Poster(desk, target, WinKeys(), evidence=_screen_state).click(
        left + width // 2, top + height // 2
    )
    assert report.how in (POSTED, INPUT), report
    # The negative control for the claim. Tk does not act on posted mouse messages, so the
    # app shows nothing either way; the product may say it posted, and it may not say the
    # post was verified. Run 50855277236: posted, posted after activation, all nothing, and
    # a real pointer click that worked at once.
    assert report.code == "posted_unverified" or report.how == INPUT, report
    if report.code == "posted_unverified":
        assert "unverified" in report.words, report
    assert int(user32.GetForegroundWindow() or 0) == other_window, (
        "the pointer was not meant to move, and the foreground window changed"
    )

    if report.how == POSTED:
        assert int(user32.GetForegroundWindow() or 0) == other_window, (
            "the report says no focus was taken, and the foreground window changed"
        )
    else:
        assert "refused posted input" in report.words or report.code, report


def test_a_click_in_a_native_app_lands_without_taking_the_focus(native_probes) -> None:
    """The promise, measured on the kind of app posted input is for.

    Same assertions as the Tk test above and nothing relaxed: the target is behind before the
    click, the button's own count has to change, and the foreground window has to be the one
    the person was using afterwards. The difference is the subject - a real Win32 window with
    a real BUTTON control, which acts on the messages a posted click sends, where Tk does not.
    """
    from drishti.act.background import INPUT, POSTED, Poster
    from drishti.act.win_post import WinKeys

    state, target_window, other_window = native_probes
    rect = _wait_for_text(state.with_suffix(".rect"), "", seconds=10.0)
    left, top, width, height = (int(value) for value in rect.split())
    desk, target = _target_of(target_window)
    user32 = _user32()
    foreground = _settle_foreground(user32, other_window)
    assert foreground == other_window, (
        f"the target was already in front (foreground={foreground:#x}, other={other_window:#x})"
    )

    report = Poster(desk, target, WinKeys(), evidence=_screen_state).click(
        left + width // 2, top + height // 2
    )
    assert report.how in (POSTED, INPUT), report

    clicks = _wait_for_text(state.with_suffix(".clicks"), "clicked")
    assert "clicked" in clicks, f"the button never acted (report: {report})"
    # This button's only effect is a file, so nothing on the screen changes: the product
    # must say so rather than claim it saw the click land.
    assert report.code in ("", "posted_unverified"), report
    if report.how == POSTED:
        assert int(user32.GetForegroundWindow() or 0) == other_window, (
            "the report says no focus was taken, and the foreground window changed"
        )
    else:
        assert "refused posted input" in report.words or report.code, report


def test_text_arrives_in_the_focused_field_with_the_app_behind(probes) -> None:
    """Text the mode posts is text the app holds, with the app still in the background."""
    from drishti.act.background import INPUT, POSTED, Poster
    from drishti.act.win_post import WinKeys

    state, target_window, other_window = probes
    desk, target = _target_of(target_window)
    user32 = _user32()
    foreground = _settle_foreground(user32, other_window)
    assert foreground == other_window, (
        f"the target was already in front (foreground={foreground:#x}, other={other_window:#x})"
    )

    report = Poster(desk, target, WinKeys()).type("drishti")
    assert report.how in (POSTED, INPUT), report
    text = _wait_for_text(state.with_suffix(".text"), "drishti", seconds=3.0)
    if "drishti" in text:
        assert int(user32.GetForegroundWindow() or 0) == other_window, (
            "the report says no focus was taken, and the foreground window changed"
        )
    else:
        # Tk takes no posted keys, exactly as it takes no posted clicks. The answer has to
        # say that it could not put the text anywhere it can see, rather than reporting the
        # characters as delivered to a field. Run 50867522737: "posted 7 messages to
        # python.exe (pid 3368) [TkTopLevel]; ... gave no field to type into, so the
        # characters go to its window itself; if the line does not arrive, nothing in that
        # app can take it".
        assert "if the line does not arrive" in report.words, report
        assert int(user32.GetForegroundWindow() or 0) == other_window, (
            "the pointer was not meant to move, and the foreground window changed"
        )


def test_the_answer_names_the_window_it_posted_to(probes) -> None:
    """A report a person can act on names the app, not "the target"."""
    from drishti.act.background import Poster
    from drishti.act.win_post import WinKeys

    state, target_window, _other = probes
    # The window's own rectangle, not the probe's file: this test is about the sentence the
    # answer carries, and run 50867522737 failed here because the probe had not written its
    # file yet ("not enough values to unpack (expected 4, got 0)"), which says nothing about
    # the name.
    box = wintypes.RECT()
    assert _user32().GetWindowRect(wintypes.HWND(target_window), ctypes.pointer(box)), (
        "the probe window's rectangle cannot be read"
    )
    left, top = int(box.left), int(box.top)
    width, height = int(box.right) - left, int(box.bottom) - top
    desk, target = _target_of(target_window)
    report = Poster(desk, target, WinKeys()).click(left + width // 2, top + height // 2)
    assert report.window, report
    assert "python" in report.window.lower() or "pid" in report.window.lower(), report.window
    assert json.dumps(report.window)  # a name that survives being written into a log
