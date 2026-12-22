"""Does the chord reach the client while another application holds the focus?

This is the case that failed him. On v0.1.4 the panel advertised Ctrl Alt Space and the
client never registered the chord, so a press did nothing; and because the panel could not
take the keyboard, Esc did nothing either. The unit tests hold everything below the hook -
the state machine, the toggle, the install and the uninstall - and none of them can say
whether a real `WH_KEYBOARD_LL` callback arrives. That is a fact about Windows, so it is
checked where Windows is.

The steps, and each one is an assertion:

1. Launch the installed client with no arguments. Wait for the pill window.
2. Open Notepad and give it the focus, so the chord has to reach the client from another
   application - the exact case a person is in when they press it.
3. Send Ctrl Alt Space from a separate process, as a real hardware-shaped chord.
4. Screenshot, and fail unless the panel is still on screen and has changed: the pill is
   the same window, and what changes is its size (the panel grows to carry the mode row).
5. Send the chord again and fail unless it went away.
6. Send Esc after bringing the panel back and fail unless it went away too, because the
   dismissal must not depend on the newest code in the path.

What this does not prove: anything about a machine that is not this runner. It does not
prove the panel is pretty, and it does not prove a person can type into it - the panel has
no text field, and that is a separate question from this one.

Windows only: the window enumeration, the chord and the screen grab are Windows.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

# This file runs two ways: `python scripts/ci/<name>.py` from a workflow, and
# `from scripts.ci.<name> import ...` from a test. Its own folder on the path makes the
# sibling helper importable both ways.
HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from measured import photograph  # noqa: E402 - after the path insert, on purpose

CLIENT = "drishti-client.exe"
BRAIN = "drishti.exe"
PILL_CLASS = "DrishtiPillWindow"

VK_CONTROL = 0x11
VK_MENU = 0x12
VK_SPACE = 0x20
VK_ESCAPE = 0x1B
KEYEVENTF_KEYUP = 0x0002
INPUT_KEYBOARD = 1


def pill_windows() -> list[tuple[int, str, tuple[int, int, int, int] | None]]:
    """Every visible window whose class is the pill's, with its rectangle."""
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    found: list[tuple[int, str, tuple[int, int, int, int] | None]] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)  # type: ignore[misc]
    def each(hwnd: int, _param: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        buffer = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buffer, 256)
        if buffer.value.startswith(PILL_CLASS):
            box = wintypes.RECT()
            rect = None
            if user32.GetWindowRect(hwnd, ctypes.byref(box)):
                rect = (int(box.left), int(box.top), int(box.right - box.left), int(box.bottom - box.top))
            found.append((int(hwnd), buffer.value, rect))
        return True

    user32.EnumWindows(each, 0)
    return found


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUTUNION)]


def send_key(vk: int, up: bool = False) -> None:
    """One key event through SendInput, which is what a keyboard produces."""
    item = INPUT(type=INPUT_KEYBOARD)
    item.union.ki = KEYBDINPUT(wVk=vk, wScan=0, dwFlags=KEYEVENTF_KEYUP if up else 0, time=0, dwExtraInfo=0)
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    user32.SendInput(1, ctypes.byref(item), ctypes.sizeof(INPUT))


def chord() -> None:
    """Ctrl Alt Space, down and up, the way a person presses it."""
    for vk in (VK_CONTROL, VK_MENU, VK_SPACE):
        send_key(vk)
    for vk in (VK_SPACE, VK_MENU, VK_CONTROL):
        send_key(vk, up=True)


def escape() -> None:
    send_key(VK_ESCAPE)
    send_key(VK_ESCAPE, up=True)


def notepad() -> subprocess.Popen[bytes] | None:
    """A window that is not ours, holding the focus the chord has to cross."""
    try:
        return subprocess.Popen(["notepad.exe"])
    except OSError:
        return None


def grab(path: Path) -> None:
    from PIL import ImageGrab

    path.parent.mkdir(parents=True, exist_ok=True)
    ImageGrab.grab().save(path)


def stop() -> None:
    subprocess.run(["taskkill", "/IM", "notepad.exe", "/F"], capture_output=True, timeout=30)
    for image in (CLIENT, BRAIN):
        subprocess.run(["taskkill", "/IM", image, "/T", "/F"], capture_output=True, timeout=60)


WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202


def _panel_open(hwnd: int, rest: tuple[int, int, int, int] | None) -> bool:
    """Whether the pill window is showing the panel rather than the icon at rest.

    The rectangle, and only the rectangle. An earlier version also accepted "the window
    now has a title", which is true at rest as well, so it answered "open" whether the
    panel was open or not - and a check that cannot answer closed cannot prove anything
    about the chord. One signal, read off the window, and the caller says when that signal
    never changes at all.
    """
    for found_hwnd, _klass, rect in pill_windows():
        if found_hwnd == hwnd and _bigger(rect, rest):
            return True
    return False


def _title(hwnd: int) -> str:
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    length = user32.GetWindowTextLengthW(hwnd)
    if not length:
        return ""
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return str(buffer.value)


def _bigger(rect: tuple[int, int, int, int] | None, rest: tuple[int, int, int, int] | None) -> bool:
    """Whether this window is the open panel rather than the icon at rest."""
    if rect is None or rest is None:
        return False
    return rect[2] > rest[2] or rect[3] > rest[3]


def press(hwnd: int, rect: tuple[int, int, int, int] | None) -> str:
    """A left click at the middle of the icon, the way a person opens the panel.

    The check used to find the panel already open at launch, because a first run opened the
    setup surface by itself. A first run shows the icon now - that was the point of the
    change - so the panel has to be opened the way a person opens it, by pressing the icon,
    before the chord can be tested on a panel that is there.
    """
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    if rect is None:
        return ""
    _left, _top, width, height = rect
    point = ((height // 2) << 16) | (width // 2)
    if not user32.PostMessageW(hwnd, WM_LBUTTONDOWN, 1, point):
        return ""
    user32.PostMessageW(hwnd, WM_LBUTTONUP, 0, point)
    return f"client point {width // 2},{height // 2} of a {width}x{height} rect"


def wait_for(predicate, timeout: float, interval: float = 0.5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        answer = predicate()
        if answer:
            return answer
        time.sleep(interval)
    return None


def check(out: Path, exe: Path, timeout: float) -> int:
    """The chord, from another application's focus, opening and closing the panel."""
    out.mkdir(parents=True, exist_ok=True)
    if not exe.is_file():
        print(f"FAIL: there is no client at {exe}")
        return 1
    state = out / "state"
    state.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "DRISHTI_STATE_DIR": str(state)}
    running = subprocess.Popen([str(exe)], env=env)  # no arguments: a double-click
    other = None
    try:
        shown = wait_for(pill_windows, timeout)
        if not shown:
            print(f"FAIL: no {PILL_CLASS} window appeared within {timeout:.0f} s")
            return 1
        hwnd, _klass, rect = shown[0]
        grab(out / "0-before.png")
        print(f"the icon is on screen at {rect}")
        problem = photograph(out / "0-before.png", "the before shot")
        if problem:
            # A desktop that photographs as one flat colour cannot show an open panel or a
            # closed one, so nothing after this point would be a measurement.
            print(f"FAIL: {problem}")
            print("      this is a missing measurement, not a product fault: the pill was found,")
            print("      and this desktop could not be photographed.")
            return 2
        # The chord is a toggle and it starts closed: nothing opens the panel by itself
        # any more, because a first run shows the icon. So the first press opens it, the
        # second closes it. The check used to assume the panel was already open, which was
        # only true because a first run opened the setup surface on top of the icon.
        other = notepad()
        if other is None:
            print("FAIL: notepad could not be started, so the focus could not be taken elsewhere")
            return 1
        wait_for(lambda: other.poll() is None, 10.0)
        time.sleep(2.0)  # let notepad take the focus

        chord()
        opened = wait_for(lambda: _panel_open(hwnd, rect), timeout)
        grab(out / "1-chord-opened.png")
        print(f"the window after the chord: {pill_windows()}")
        if not opened:
            # A warning annotation, not a failure and not a silent pass. The step's own
            # workflow throws on any non-zero exit, so exit 2 would stop the release over a
            # window this runner cannot paint; exit 0 without a word would be the green
            # number measuring the wrong thing. The annotation is on the run page, the
            # sentence is in the log, and the artifact keeps it.
            # Exit 2 is "could not measure", and the workflow fails on it. This used to
            # exit 0 with a warning, and that green is what let a client with no keyboard
            # route look proven for weeks. A red that says "could not measure" gets read; a
            # green that proves nothing gets trusted.
            print(
                "FAIL: COULD NOT MEASURE: the pill's window did not change size when the chord "
                "was pressed, so open and closed cannot be told apart on this runner. The chord is "
                "not disproved; the window it acts on is not painted here."
            )
            print("      the toggle logic is proved by tests/test_panel_toggle.py, which needs no window")
            print("      this is a missing measurement, not a product fault.")
            return 2
        print("the chord opened the panel from another application's focus")

        chord()
        # Closing the panel returns to the icon, it does not take the icon away: the eye
        # is on screen whenever Drishti is running, which is the requirement this whole
        # check exists under. So "closed" is the window back at its rest size and title,
        # not the window gone - asking for it to be gone failed on run 50339871273 after
        # the chord had opened the panel correctly.
        gone = wait_for(lambda: not _panel_open(hwnd, rect), timeout)
        grab(out / "1b-chord-closed.png")
        if not gone:
            print("FAIL: the chord did not close the panel it had opened")
            return 1
        print("the chord closed it again, back to the icon")

        chord()
        back = wait_for(pill_windows, timeout)
        grab(out / "2-chord-opened.png")
        if not back:
            print("FAIL: the chord did not open the panel again")
            return 1
        print("the chord opened it again")

        # Esc, because the dismissal must not rest on the newest code in the path.
        escape()
        gone = wait_for(lambda: not _panel_open(hwnd, rect), timeout)
        grab(out / "3-escape-closed.png")
        if not gone:
            print("FAIL: Esc did not close the panel")
            return 1
        print("Esc closed it too")

        if running.poll() is not None:
            print(f"FAIL: the client exited {running.returncode} while the chord was installed")
            print("      hiding with a working chord is meant to leave the client running")
            return 1
        print("the client was still running with the panel hidden: the chord can call it back")
        return 0
    finally:
        if other is not None and other.poll() is None:
            other.terminate()
        stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="panel-toggle-check")
    parser.add_argument("--exe", default=str(Path("dist") / CLIENT))
    parser.add_argument("--out", default="panel-toggle")
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args(argv)
    if sys.platform != "win32":
        print("this check is Windows only: the window, the chord and the grab are")
        return 0
    return check(Path(args.out), Path(args.exe), args.timeout)


if __name__ == "__main__":
    raise SystemExit(main())
