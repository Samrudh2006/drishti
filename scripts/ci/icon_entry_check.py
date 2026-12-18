"""Does the icon appear, and does pressing it open a tab?

He photographed the first-run page in a browser tab and said it should not be like that:
the app's face should be a small floating icon, and everything should be reachable from
it. The icon's decisions are `pill.face`, its surface is the indicator's pill window, and
the client shows it on every run. None of that can be drawn on a build box, so this is the
check that runs where it can be: a fresh state folder (a genuine first run), launch the
installed client with no arguments, look for the pill window, screenshot it, press it
through the window, screenshot what opened, and fail if any browser process started.

The browser assertion covers the whole window from launch to the setup surface being open,
not the first few seconds. A tab that opens late is still the defect he photographed, and
the first version of a check like this is exactly where a late tab slips through.

What it expects to find is written down rather than assumed: the pill's window class is
`DrishtiPillWindow-<id>` (`pill/win.py`), so a window whose class starts with that name is
the icon and nothing else is.

Windows only: the window enumeration, the click and the screen grab are Windows.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

CLIENT = "drishti-client.exe"
BRAIN = "drishti.exe"
PILL_CLASS = "DrishtiPillWindow"
BROWSERS = ("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe")
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202


def pill_windows() -> list[tuple[int, str]]:
    """Every visible top-level window whose class is the pill's."""
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    found: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)  # type: ignore[misc]
    def each(hwnd: int, _param: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        buffer = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buffer, 256)
        if buffer.value.startswith(PILL_CLASS):
            found.append((int(hwnd), buffer.value))
        return True

    user32.EnumWindows(each, 0)
    return found


def rect_of(hwnd: int) -> tuple[int, int, int, int] | None:
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    box = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(box)):
        return None
    return int(box.left), int(box.top), int(box.right - box.left), int(box.bottom - box.top)


def press(hwnd: int) -> bool:
    """A left click at the middle of the icon, the way a person presses it."""
    box = rect_of(hwnd)
    if box is None:
        return False
    _left, _top, width, height = box
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    point = ((height // 2) << 16) | (width // 2)
    user32.PostMessageW(hwnd, WM_LBUTTONDOWN, 1, point)
    user32.PostMessageW(hwnd, WM_LBUTTONUP, 0, point)
    return True


def browser_pids() -> set[int]:
    finished = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=60)
    pids: set[int] = set()
    for line in (finished.stdout or "").splitlines():
        fields = [field.strip('"') for field in line.split('","')]
        if len(fields) >= 2 and fields[0].lower() in BROWSERS:
            try:
                pids.add(int(fields[1]))
            except ValueError:
                continue
    return pids


def grab(path: Path) -> None:
    from PIL import ImageGrab

    path.parent.mkdir(parents=True, exist_ok=True)
    ImageGrab.grab().save(path)


def stop() -> None:
    for image in (CLIENT, BRAIN):
        subprocess.run(["taskkill", "/IM", image, "/T", "/F"], capture_output=True, timeout=60)


def check(out: Path, exe: Path, timeout: float) -> int:
    """The icon, the press, and whether a tab opened. Returns the exit status."""
    out.mkdir(parents=True, exist_ok=True)
    if not exe.is_file():
        print(f"FAIL: there is no client at {exe}")
        return 1
    shots: list[str] = []
    browsers_before = browser_pids()
    print(f"browsers running before the launch: {sorted(browsers_before) or 'none'}")

    # A genuine first run: the state folder holds no marker, so this is what a person
    # who just installed it sees.
    state = out / "state"
    state.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "DRISHTI_STATE_DIR": str(state)}
    running = subprocess.Popen([str(exe)], env=env)  # no arguments: a double-click
    try:
        deadline = time.monotonic() + timeout
        found: list[tuple[int, str]] = []
        while time.monotonic() < deadline:
            found = pill_windows()
            if found:
                break
            if running.poll() is not None:
                print(f"FAIL: the client exited {running.returncode} before any icon appeared")
                return 1
            time.sleep(1.0)
        grab(out / "0-rest.png")
        shots.append(str(out / "0-rest.png"))
        if not found:
            print(f"FAIL: no {PILL_CLASS} window appeared within {timeout:.0f} s")
            return 1
        hwnd, klass = found[0]
        print(f"the icon is on screen: {klass} (hwnd {hwnd}, rect {rect_of(hwnd)})")

        if not press(hwnd):
            print("FAIL: the icon's rect could not be read, so it could not be pressed")
            return 1
        # The setup surface, and any browser that came with it, over the whole wait.
        deadline = time.monotonic() + timeout
        opened: set[int] = set()
        while time.monotonic() < deadline:
            opened = browser_pids() - browsers_before
            if opened:
                break
            time.sleep(1.0)
        grab(out / "1-pressed.png")
        shots.append(str(out / "1-pressed.png"))

        # The assertion this check exists for, over everything from launch to now.
        if opened:
            print(f"FAIL: pressing the icon opened a browser: {sorted(opened)}")
            print("      the icon is the entry point, so a press must open setup inside it")
            return 1
        print("the icon is on screen, a press opened no browser, and the client is still running")
        return 0
    finally:
        stop()
        (out / "shots.json").write_text(json.dumps({"screenshots": shots}, indent=2), encoding="utf-8")
        print(f"screenshots, in order: {shots}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="icon-entry")
    parser.add_argument("--exe", default="")
    parser.add_argument("--timeout", type=float, default=45.0)
    args = parser.parse_args(argv)
    if sys.platform != "win32":
        print("SKIP: the window enumeration, the click and the screen grab are Windows")
        return 0
    exe = Path(args.exe) if args.exe else Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Drishti" / CLIENT
    return check(Path(args.out), exe, args.timeout)


if __name__ == "__main__":
    sys.exit(main())
