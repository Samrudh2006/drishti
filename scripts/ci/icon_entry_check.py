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
# WebView2 hosts our own panel in a browser-shaped process. Counting it as a tab would
# report the panel we just built as the defect it replaced, so it is named and excluded.
WEBVIEW_HOST = "msedgewebview2.exe"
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


def browser_processes() -> list[tuple[int, str, str]]:
    """Browser-shaped processes as (pid, executable, command line).

    One query, because the command line is what tells a real browser from the WebView2
    runtime hosting our own window: both are `msedge*.exe`-shaped, and only one of them is
    a tab. A process whose command line cannot be read comes back with an empty one, which
    `is_real_browser` treats as not a tab - the check must not fail on a permission.
    """
    script = (
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.Name -match 'chrome|msedge|firefox|brave|opera' } | "
        "ForEach-Object { \"$($_.ProcessId)`t$($_.Name)`t$($_.CommandLine)\" }"
    )
    finished = subprocess.run(
        ["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=120
    )
    found: list[tuple[int, str, str]] = []
    for line in (finished.stdout or "").splitlines():
        parts = line.split("\t")
        if len(parts) < 2 or not parts[0].strip().isdigit():
            continue
        found.append((int(parts[0].strip()), parts[1].strip().lower(), parts[2] if len(parts) > 2 else ""))
    return found


def is_our_panel(exe: str, command_line: str) -> bool:
    """Whether this process is the WebView2 runtime hosting our own setup window."""
    return exe.lower() == WEBVIEW_HOST


def is_real_browser(exe: str, command_line: str, url: str = "") -> bool:
    """Whether this process is a browser a person would call a tab.

    The WebView2 host is not one. A browser whose command line carries our loopback URL is
    one, and so is a browser that was launched with any http address; a process whose
    command line could not be read is not counted, because a permission problem is not a
    tab.
    """
    name = exe.lower()
    if name == WEBVIEW_HOST:
        return False
    if name not in BROWSERS:
        return False
    line = command_line or ""
    if not line.strip():
        return False
    if url and url.split("/s/")[0] in line:
        return True
    return "http://" in line or "https://" in line


def tabs_opened(before: set[int], after: list[tuple[int, str, str]], url: str = "") -> list[tuple[int, str]]:
    """The browsers that are new since `before` and are real browsers, as (pid, exe)."""
    return [
        (pid, exe) for pid, exe, line in after if pid not in before and is_real_browser(exe, line, url)
    ]


def client_log(env: dict[str, str]) -> list[str]:
    """The client's own log, if it wrote one. Never raises: a missing log is not a failure."""
    try:
        local = env.get("LOCALAPPDATA") or os.environ.get("LOCALAPPDATA", "")
        if not local:
            return []
        target = Path(local) / "Drishti" / "drishti.log"
        if not target.exists():
            return ["(no log file: the client wrote none)"]
        return target.read_text(encoding="utf-8", errors="replace").splitlines()[-20:]
    except Exception as exc:  # a log we cannot read is a note, not a failed run
        return [f"(the log could not be read: {type(exc).__name__}: {exc})"]


def grab(path: Path, box: tuple[int, int, int, int] | None = None) -> None:
    """The screen, or just `box` (left, top, width, height).

    The whole-desktop grab is what the first run of this check produced, and the job's
    console window sits over the pill's rect - so the picture that was supposed to show
    the icon showed the console instead. An artifact that does not show the thing it is
    proving is worse than no artifact, because it looks like proof.
    """
    from PIL import ImageGrab

    path.parent.mkdir(parents=True, exist_ok=True)
    if box is None:
        ImageGrab.grab().save(path)
        return
    left, top, width, height = box
    ImageGrab.grab(bbox=(left, top, left + width, top + height)).save(path)


def stop() -> None:
    for image in (CLIENT, BRAIN):
        subprocess.run(["taskkill", "/IM", image, "/T", "/F"], capture_output=True, timeout=60)


def panel_windows() -> list[tuple[int, str]]:
    """Visible windows titled with the setup panel's title."""
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    found: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)  # type: ignore[misc]
    def each(hwnd: int, _param: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length:
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            if "drishti" in buffer.value.lower():
                found.append((int(hwnd), buffer.value))
        return True

    user32.EnumWindows(each, 0)
    return found


def check(out: Path, exe: Path, timeout: float) -> int:
    """The icon, the press, and whether a tab opened. Returns the exit status."""
    out.mkdir(parents=True, exist_ok=True)
    if not exe.is_file():
        print(f"FAIL: there is no client at {exe}")
        return 1
    shots: list[str] = []
    browsers_before = {pid for pid, _exe, _line in browser_processes()}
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
        if not found:
            grab(out / "0-rest.png")
            shots.append(str(out / "0-rest.png"))
            print(f"FAIL: no {PILL_CLASS} window appeared within {timeout:.0f} s")
            return 1
        hwnd, klass = found[0]
        grab(out / "0-rest.png", rect_of(hwnd))
        shots.append(str(out / "0-rest.png"))
        print(f"the icon is on screen: {klass} (hwnd {hwnd}, rect {rect_of(hwnd)})")
        # The client is a windowed exe: it has no console, so everything it would have
        # printed goes to its own log file. Read it here rather than needing a console.
        for line in client_log(env):
            print(f"client log: {line}")
        # What is already open BEFORE the press. Without this the check cannot tell a tab
        # the press opened from a tab the client opened on its own at launch, and the first
        # two runs could not answer that - the same browser would be reported either way.
        already = browsers_before
        at_rest = browser_processes()
        print(f"browsers open with the icon at rest, before any press: {sorted(set(at_rest) - set(already)) or 'none'}")

        if not press(hwnd):
            print("FAIL: the icon's rect could not be read, so it could not be pressed")
            return 1
        # The setup surface, and any browser that came with it, over the whole wait.
        deadline = time.monotonic() + timeout
        opened: list[tuple[int, str]] = []
        panel: list[tuple[int, str]] = []
        while time.monotonic() < deadline:
            opened = tabs_opened(browsers_before, browser_processes())
            panel = panel_windows()
            if opened or panel:
                break
            time.sleep(1.0)
        grab(out / "1-pressed.png")
        shots.append(str(out / "1-pressed.png"))

        # The assertion this check exists for, over everything from launch to now. The
        # panel is our own window; the WebView2 runtime hosting it is not a tab.
        if opened:
            print(f"FAIL: pressing the icon opened a browser: {opened}")
            print("      the icon is the entry point, so a press must open setup inside it")
            return 1
        if not panel:
            print("FAIL: pressing the icon opened neither a browser nor a setup window")
            return 1
        print(f"the icon is on screen and a press opened our own window: {panel}")
        print("no browser was started at any point between the launch and that window")
        return 0
    finally:
        stop()
        (out / "shots.json").write_text(json.dumps({"screenshots": shots}, indent=2), encoding="utf-8")
        print(f"screenshots, in order: {shots}")
        for line in client_log(env):
            print(f"client log (after the press): {line}")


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
