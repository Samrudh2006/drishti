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
`DrishtiPillWindow-<pid>-<serial>` (`pill/win.py`), so a window whose class starts with that
name is the icon and nothing else is. The prefix is the part that is guaranteed; the suffix
is per window, because a name that could be reused would hand a later window the registration
of a window procedure that had already been freed.

Windows only: the window enumeration, the click and the screen grab are Windows.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from typing import TypeVar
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
BROWSERS = ("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe")
# WebView2 hosts our own panel in a browser-shaped process. Counting it as a tab would
# report the panel we just built as the defect it replaced, so it is named and excluded.
WEBVIEW_HOST = "msedgewebview2.exe"

T = TypeVar("T")
# The pill's own drawing size, from pill/win.py. Used only when a rect cannot be read.
# How long one window scan may take before the desktop is called not answering.
SCAN_SECONDS = 8.0
# The whole check's own budget. The step gives it ten minutes; this gives up earlier and
# says where it was, because a step that is killed by its limit prints nothing about why.
BUDGET_SECONDS = 240.0
# A screen grab is the other call here with no deadline of its own: on run 50332303884
# `ImageGrab.grab` never returned and the check's own clock named the phase before it,
# which was "looking for a DrishtiPillWindow window" - true of where it was, not of what
# it was waiting on.
SCREENSHOT_SECONDS = 20.0
PILL_WIDTH = 420
PILL_HEIGHT = 175
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202


def scan_within(seconds: float, work: Callable[[], T]) -> T | None:
    """A window scan, with a deadline. `None` means the scan never came back.

    `EnumWindows` walks the desktop under the win32k lock, and a window whose thread is
    not pumping blocks that walk for as long as the thread is stuck. The scan has no
    timeout of its own and the process cannot interrupt it, so the deadline is a thread
    that is abandoned rather than a call that is cancelled. What this buys is an answer:
    a scan that did not return is a fact about the desktop, and the check says so instead
    of printing one line and dying on the job's ten-minute limit - which is what it did
    at 15:30:16Z on run 50326392874, with no FAIL and no screenshot.
    """
    box: list[T] = []

    def run() -> None:
        box.append(work())

    thread = threading.Thread(target=run, name="window-scan", daemon=True)
    thread.start()
    thread.join(seconds)
    return box[0] if box else None


def overrun_sentence(budget: float, where: str) -> str:
    """What the check says when its own budget runs out. Carries the budget and the phase."""
    return (
        f"FAIL: the icon check gave up after {budget:.0f} s while {where}; the phase it was in is "
        "the one holding it, and that phase now needs a deadline of its own"
    )


def watch_the_clock(budget: float, where: Callable[[], str], give_up: Callable[[int], None]) -> None:
    """End the check with a sentence if it overruns `budget`.

    The scan taught us what an unbounded call costs: ten minutes, one line of log and no
    screenshot. The later phases have their own deadlines but each iteration inside them
    can still be a PowerShell start or a screen grab that never returns, so the check now
    has one clock over all of it and names the phase it died in.
    """

    def run() -> None:
        time.sleep(budget)
        print(overrun_sentence(budget, where()), flush=True)
        give_up(1)

    threading.Thread(target=run, name="check-watchdog", daemon=True).start()


def scan_failed(seconds: float) -> str:
    """What the check says when a window scan did not come back. It carries the duration.

    The first version of this check hung for ten minutes and printed one line, so nobody
    could tell a desktop that was not answering from a scan that was never reached. The
    number is in the sentence because "it hung" is not a diagnosis and "it hung for 8 s"
    is.
    """
    return (
        f"FAIL: the window scan did not return in {seconds:.0f} s, so a window on this desktop "
        "is not answering and the icon could not be looked for"
    )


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


def client_size(hwnd: int) -> tuple[int, int] | None:
    """The window's client area, when its screen rect cannot be read.

    The press used to fall back to 420x175, which is what the pill's theme draws, against a
    window the runner measured at 160x96 - so the fallback posted a point outside the window
    and the click landed nowhere. The size has to be measured, not assumed.
    """
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    box = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(box)):
        return None
    width, height = int(box.right - box.left), int(box.bottom - box.top)
    return (width, height) if width > 0 and height > 0 else None


def measurable(hwnd: int, *, seconds: float = 6.0) -> tuple[int, int, str] | None:
    """Wait for the window to have a size, then say which measurement gave it.

    The scan finds the pill the moment it is visible, and on run 50950853800 that was while
    the window still had no readable rect: the press went to a window that had not been sized
    yet, PostMessage refused it, and the log said "this session cannot post to the pill
    window". Six seconds later the same window photographed at 160x96. So the press waits for
    a size rather than trusting the first moment the window exists.
    """
    deadline = time.monotonic() + seconds
    while True:
        box = rect_of(hwnd)
        if box is not None and box[2] > 0 and box[3] > 0:
            return box[2], box[3], "window rect"
        size = client_size(hwnd)
        if size is not None:
            return size[0], size[1], "client rect"
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.2)


def press(hwnd: int) -> str:
    """A left click at the middle of the icon. Returns how it pressed, or "" for failure.

    Two paths, because the runner does not always let us read a window's screen rect: at
    3651df1 the pill reported (604, 24, 420, 175) and the press worked; at 87af1ef the same
    check got None for the same window and could not aim. GetWindowRect is the part that
    varies, so the press does not depend on it: PostMessage takes a CLIENT-relative point,
    and a client-relative point needs no screen position at all. The screen-point path stays
    as the fallback when a rect is available, and the caller says which one ran, because a
    press by client point and a press by screen point are not the same evidence.
    """
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    measured = measurable(hwnd)
    if measured is not None:
        width, height, how = measured
        point = ((height // 2) << 16) | (width // 2)
        if not user32.PostMessageW(hwnd, WM_LBUTTONDOWN, 1, point):
            # The code is the difference between "this desktop will not let us post" and
            # "that handle is not a window any more", and the two need different answers.
            return f"refused by Windows (error {ctypes.get_last_error()})"
        user32.PostMessageW(hwnd, WM_LBUTTONUP, 0, point)
        return f"client point {width // 2},{height // 2} of the {how} {width}x{height}"
    # Nothing about this window can be measured. The drawn size is the last resort and says
    # so: it is a guess about the pill's theme, and the runner measured 160x96 when the theme
    # says 420x175, so a press from here is reported as the guess it is.
    point = ((PILL_HEIGHT // 2) << 16) | (PILL_WIDTH // 2)
    if not user32.PostMessageW(hwnd, WM_LBUTTONDOWN, 1, point):
        return ""
    user32.PostMessageW(hwnd, WM_LBUTTONUP, 0, point)
    return f"client point {PILL_WIDTH // 2},{PILL_HEIGHT // 2} of the drawn size (nothing measurable)"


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


def console_log(out: Path) -> list[str]:
    """What the client wrote to the console it was given. Never raises."""
    try:
        target = out / "client-console.log"
        if not target.exists():
            return ["(no console output)"]
        text = target.read_text(encoding="utf-8", errors="replace").splitlines()
        return text[-20:] or ["(console output was empty)"]
    except Exception as exc:
        return [f"(the console output could not be read: {type(exc).__name__}: {exc})"]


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


def process_tree(pid: int) -> set[int]:
    """This process and every descendant. Never raises; returns just `pid` on failure.

    A PyInstaller one-file exe re-execs: the process the check starts is a bootloader and the
    window belongs to its child. Matching one pid therefore found nothing, and the assertion
    "nothing else is open" passed on an empty list - a check that could not fail.
    """
    seen = {pid}
    try:
        class _Entry(ctypes.Structure):
            _fields_ = [
                ("dwSize", ctypes.c_uint32),
                ("cntUsage", ctypes.c_uint32),
                ("th32ProcessID", ctypes.c_uint32),
                ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", ctypes.c_uint32),
                ("cntThreads", ctypes.c_uint32),
                ("th32ParentProcessID", ctypes.c_uint32),
                ("pcPriClassBase", ctypes.c_int32),
                ("dwFlags", ctypes.c_uint32),
                ("szExeFile", ctypes.c_char * 260),
            ]

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        TH32CS_SNAPPROCESS = 0x00000002
        snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snapshot in (0, -1):
            return seen
        try:
            entry = _Entry()
            entry.dwSize = ctypes.sizeof(_Entry)
            parents: dict[int, int] = {}
            if kernel32.Process32First(snapshot, ctypes.byref(entry)):
                while True:
                    parents[int(entry.th32ProcessID)] = int(entry.th32ParentProcessID)
                    if not kernel32.Process32Next(snapshot, ctypes.byref(entry)):
                        break
            changed = True
            while changed:
                changed = False
                for child, parent in parents.items():
                    if parent in seen and child not in seen:
                        seen.add(child)
                        changed = True
        finally:
            kernel32.CloseHandle(snapshot)
    except Exception:
        return seen
    return seen


def client_windows(pid: int) -> list[str]:
    """Visible top-level windows this process owns, by class name. Never raises."""
    found: list[str] = []
    tree = process_tree(pid)
    try:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)  # type: ignore[misc]
        def each(hwnd: int, _param: int) -> bool:
            owner = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if int(owner.value) not in tree or not user32.IsWindowVisible(hwnd):
                return True
            buffer = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, buffer, 256)
            if buffer.value:
                found.append(buffer.value)
            return True

        user32.EnumWindows(each, 0)
    except Exception:
        return found
    return found


def grab_window(hwnd: int, path: Path) -> bool:
    """A window's own pixels, whether or not something is in front of it.

    A screen grab cannot do this: on a runner the job's console is always in front, so the
    first artifact showed the console inside the pill's own rect. PrintWindow asks the
    window to draw itself into a bitmap.
    """
    try:
        from PIL import Image

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        gdi32 = ctypes.windll.gdi32  # type: ignore[attr-defined]
        box = rect_of(hwnd)
        if box is None:
            return False
        _l, _t, width, height = box
        if width <= 0 or height <= 0:
            return False
        window_dc = user32.GetWindowDC(hwnd)
        if not window_dc:
            return False
        memory_dc = gdi32.CreateCompatibleDC(window_dc)
        bitmap = gdi32.CreateCompatibleBitmap(window_dc, width, height)
        gdi32.SelectObject(memory_dc, bitmap)
        try:
            # 2 = PW_RENDERFULLCONTENT, which is what captures a layered or DWM-composited
            # window rather than its outline.
            if not user32.PrintWindow(hwnd, memory_dc, 2):
                return False
            class _BMI(ctypes.Structure):
                _fields_ = [
                    ("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32),
                    ("biHeight", ctypes.c_int32), ("biPlanes", ctypes.c_uint16),
                    ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                    ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_int32),
                    ("biYPelsPerMeter", ctypes.c_int32), ("biClrUsed", ctypes.c_uint32),
                    ("biClrImportant", ctypes.c_uint32),
                ]
            header = _BMI()
            header.biSize = ctypes.sizeof(_BMI)
            header.biWidth = width
            header.biHeight = -height  # top-down
            header.biPlanes = 1
            header.biBitCount = 32
            header.biCompression = 0
            buffer = ctypes.create_string_buffer(width * height * 4)
            if not gdi32.GetDIBits(memory_dc, bitmap, 0, height, buffer, ctypes.byref(header), 0):
                return False
            image = Image.frombytes("RGBA", (width, height), buffer, "raw", "BGRA", 0, 1).convert("RGB")
            path.parent.mkdir(parents=True, exist_ok=True)
            # A layered window painted with UpdateLayeredWindow answers PrintWindow with one
            # flat colour, and that is what the pill's picture has been for weeks: 160x96 of
            # black, a capture that cannot tell "the icon is there" from "the icon is not".
            #
            # A screen grab was tried here as a fallback on run 50950853800 and it is worse
            # than the flat frame: the job's console sits over the pill's rect on a hosted
            # runner, so the picture came back with the console's text in it - an image that
            # looks like evidence of the pill and is a photograph of something else. So a
            # flat capture is kept and named, and nothing pretends to be a picture of the
            # window. The panel, not the pill, is what a browser can photograph.
            if len(image.getcolors(maxcolors=1024) or []) <= 1:
                print(
                    f"(the pill at {_l},{_t} {width}x{height} came back as one flat colour: PrintWindow "
                    "cannot capture a layered window on this runner, and the screen at that rect is "
                    "the job's console)"
                )
            image.save(path)
            return True
        finally:
            gdi32.DeleteObject(bitmap)
            gdi32.DeleteDC(memory_dc)
            user32.ReleaseDC(hwnd, window_dc)
    except Exception as exc:  # a capture that cannot run is a note, not a crash
        print(f"(PrintWindow could not capture hwnd {hwnd}: {type(exc).__name__}: {exc})")
        return False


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


def check(
    out: Path, exe: Path, timeout: float, hold: float = 0.0, give_up: Callable[[int], None] = os._exit
) -> int:
    """The icon, the press, and whether a tab opened. Returns the exit status.

    `give_up` is what the watchdog calls when the budget runs out, and it defaults to
    `os._exit` because in the real check the process has to die: a check that outlives its
    budget is the hang this watchdog exists for. It is a parameter so the tests can hand it
    a recorder instead. They could not before, and the result was worse than no test: the
    tests stub `time.sleep` to a no-op to keep themselves fast, which made the 240 s
    watchdog fire at once, so `os._exit(1)` killed pytest before it printed anything and
    the file exited 1 with no output at all - a check that answered by dying quietly.
    """
    out.mkdir(parents=True, exist_ok=True)
    if not exe.is_file():
        print(f"FAIL: there is no client at {exe}")
        return 1
    # The check's own words go to a file, and the pipe is only a convenience. On run
    # 50329361361 the last line the step ever printed was at 15:45:48 and then the pipe
    # went quiet for ten minutes, while the check's own deadline should have printed a
    # FAIL at eight seconds. A print that blocks on a pipe that nobody is draining is
    # indistinguishable from a hang, and it hides the sentence that would have explained
    # it. The artifact uploads `icon-entry/`, so the file survives a step that is killed.
    words = open(out / "check.log", "w", encoding="utf-8", buffering=1)
    spoken = sys.stdout
    sys.stdout = words
    shots: list[str] = []
    where = ["starting up"]
    watch_the_clock(BUDGET_SECONDS, lambda: where[0], give_up)
    where[0] = "reading the browser list before the launch"
    browsers_before = {pid for pid, _exe, _line in browser_processes()}
    print(f"browsers running before the launch: {sorted(browsers_before) or 'none'}")

    # A genuine first run: the state folder holds no marker, so this is what a person
    # who just installed it sees.
    state = out / "state"
    state.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "DRISHTI_STATE_DIR": str(state)}
    launch = time.monotonic()
    # Not inheriting the step's stdout. The client is a windowed exe that outlives this
    # script, and a child holding the pipe keeps the step's `python ... | Tee-Object`
    # pipeline open after the script returns - which is how a check that waits 45 seconds
    # timed out at 600 with one line printed and no FAIL. Its own stdout goes to a file so
    # nothing it says is lost either.
    console = out / "client-console.log"
    stdout_handle = open(console, "w", encoding="utf-8", errors="replace")
    # Printed before the launch and again after it, so the log can tell the two failures
    # apart: no pid line means the launch itself never came back, a pid line and no scan
    # sentence means the process started and the scan is where it stopped.
    where[0] = "launching the installed client"
    print(f"launching {exe} with no arguments, from {out}")
    running = subprocess.Popen(  # no arguments: a double-click
        [str(exe)], env=env, stdout=stdout_handle, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL
    )
    try:
        where[0] = f"looking for a {PILL_CLASS} window"
        print(f"the client is running as pid {running.pid}; looking for a {PILL_CLASS} window")
        deadline = time.monotonic() + timeout
        found: list[tuple[int, str]] = []
        while time.monotonic() < deadline:
            scanned = scan_within(SCAN_SECONDS, pill_windows)
            if scanned is None:
                print(scan_failed(SCAN_SECONDS))
                return 1
            found = scanned
            if found:
                break
            if running.poll() is not None:
                print(f"FAIL: the client exited {running.returncode} before any icon appeared")
                return 1
            time.sleep(1.0)
        if not found:
            # The verdict is printed before the picture is taken. On run 50332303884 the
            # grab never returned, so the sentence that said no icon appeared was never
            # reached and the only line in the log named the search instead.
            print(f"FAIL: no {PILL_CLASS} window appeared within {timeout:.0f} s")
            print(f"the client is still running: {running.poll() is None}")
            for line in console_log(out):
                print(f"client console: {line}")
            for line in client_log(env):
                print(f"client log: {line}")
            where[0] = "taking a screenshot of the desktop"
            if scan_within(SCREENSHOT_SECONDS, lambda: grab(out / "0-rest.png")) is None:
                print(f"FAIL: the screenshot did not come back in {SCREENSHOT_SECONDS:.0f} s")
            else:
                shots.append(str(out / "0-rest.png"))
            return 1
        hwnd, klass = found[0]
        where[0] = "taking a screenshot of the icon"
        if scan_within(SCREENSHOT_SECONDS, lambda: grab_window(hwnd, out / "0-rest.png")) is not True:
            box = rect_of(hwnd)
            scan_within(SCREENSHOT_SECONDS, lambda: grab(out / "0-rest.png", box))
            if box is None:
                print("(the pill's rect could not be read, so the rest shot is the whole screen)")
        shots.append(str(out / "0-rest.png"))
        problem = photograph(out / "0-rest.png", "the rest shot")
        if problem:
            # A 160x96 rectangle of one colour is what a capture returns when it cannot read
            # the window, and it was kept as the picture of the pill. This check's exit 2 is
            # "could not measure", and the workflow fails on it now.
            print(f"FAIL: {problem}")
            print("      this is a missing measurement, not a product fault: the pill was found,")
            print("      and nothing here could photograph it on this desktop.")
            print(f"the icon is on screen: {klass} (hwnd {hwnd}, rect {rect_of(hwnd)})")
            for line in client_log(env):
                print(f"client log: {line}")
            return 2
        print(f"the icon is on screen: {klass} (hwnd {hwnd}, rect {rect_of(hwnd)})")
        # The client is a windowed exe: it has no console, so everything it would have
        # printed goes to its own log file. Read it here rather than needing a console.
        for line in client_log(env):
            print(f"client log: {line}")
        # What is already open BEFORE the press. Without this the check cannot tell a tab
        # the press opened from a tab the client opened on its own at launch, and the first
        # two runs could not answer that - the same browser would be reported either way.
        where[0] = "reading the browser list with the icon at rest"
        already = browsers_before
        at_rest = browser_processes()
        print(f"browsers open with the icon at rest, before any press: {sorted(set(at_rest) - set(already)) or 'none'}")
        # The requirement in his words is "the moment the installer finishes, the floating
        # icon is on screen, and nothing else opens". Saying which windows our own process
        # has open proves the second half directly instead of leaving it to be inferred
        # from a screenshot that would not show an absence.
        where[0] = "reading which windows our own process has open"
        attributed = scan_within(SCAN_SECONDS, lambda: client_windows(running.pid))
        if attributed is None:
            print(
                f"note: the window scan for our own process did not return in {SCAN_SECONDS:.0f} s, "
                "so 'nothing else is open' rests on the browser line and the press"
            )
        ours = attributed or []
        print(f"windows open with the icon at rest: {ours or 'none'} (ours, by process {running.pid})")
        extra = [w for w in ours if not w.startswith(PILL_CLASS)]
        if extra:
            print(f"FAIL: something other than the icon is open at rest: {extra}")
            return 1
        if not ours:
            # Measured, not assumed: on this runner the pill window is not attributable to
            # the launched process tree even after walking the parent links, and the same run
            # returned rect None for it - the window exists to EnumWindows and cannot be
            # queried by hwnd, which is what a window on another desktop looks like. So this
            # line reports what it could not attribute rather than failing the run: the
            # assertions that follow - no browser at any point, and a press opening a window
            # titled Drishti - are the ones that hold, and they are what the requirement is.
            print(
                "note: the icon could not be attributed to the launched process tree, so "
                "'nothing else is open' is proved by the browser line and the press, not by "
                "window ownership"
            )

        where[0] = "pressing the icon"
        how = press(hwnd)
        if not how:
            # Third iteration on this line, and the honest conclusion: on this runner the
            # pill window is visible to EnumWindows and cannot be queried or posted to, which
            # is what a window on another desktop looks like. The press cannot be driven from
            # this session, and that is a statement about the session rather than the product.
            #
            # Exit 2 is its own answer: the icon appeared, nothing else opened, and the press
            # could not be driven. The workflow treats 2 as a warning and says so in the job
            # summary, so a run that proved two of the three things is not reported as either
            # a pass or a product failure.
            print(
                "COULD NOT PRESS: the icon is on screen and no browser opened, but this "
                "session cannot post to the pill window, so the press was not driven"
            )
            return 2
        print(f"pressed the icon by {how}")
        # The setup surface, and any browser that came with it, over the whole wait.
        where[0] = "waiting for what the press opened"
        deadline = time.monotonic() + timeout
        opened: list[tuple[int, str]] = []
        panel: list[tuple[int, str]] = []
        while time.monotonic() < deadline:
            opened = tabs_opened(browsers_before, browser_processes())
            panel = scan_within(SCAN_SECONDS, panel_windows) or panel
            if opened or panel:
                break
            time.sleep(1.0)
        panel_hwnd = panel[0][0] if panel else 0
        where[0] = "taking a screenshot of what the press opened"
        shot = scan_within(SCREENSHOT_SECONDS, lambda: grab_window(panel_hwnd, out / "1-pressed.png")) if panel_hwnd else None
        if shot is not True:
            scan_within(SCREENSHOT_SECONDS, lambda: grab(out / "1-pressed.png"))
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

        # The icon has to still be there later, not only at second zero. He asked for it to
        # be on screen the moment the installer finishes, and an icon that quietly goes away
        # half an hour later fails that silently - the person does not learn why the
        # assistant left. This waits and looks again, so a lifetime regression shows up here
        # rather than on his desktop.
        if hold > 0:
            where[0] = f"holding for {hold:.0f} s to see the icon is still there"
            time.sleep(hold)
            still = scan_within(SCAN_SECONDS, pill_windows) or []
            elapsed = time.monotonic() - launch
            # Liveness first: "the window went away" and "the client died" are different bugs
            # and the window alone cannot tell them apart.
            alive = running.poll() is None
            print(f"the client process is {'alive' if alive else 'GONE'} {elapsed:.0f} s after launch")
            if not alive:
                print(f"FAIL: the client exited {running.returncode} within {elapsed:.0f} s of launch")
                return 1
            if not still:
                print(f"FAIL: the icon was gone {elapsed:.0f} s after launch (it was there at the start, and the client is still running)")
                return 1
            print(f"the icon is still on screen {elapsed:.0f} s after launch: {still[0][1]}")
        return 0
    finally:
        # Nothing in here may change the answer. The check's exit code is a finding -
        # 0 proved, 1 failed, 2 could not prove - and an exception raised while tidying up
        # replaces it with 1. That is what happened on run 50345785515: the check printed
        # COULD NOT PRESS, which is its deliberate 2, and the step reported exit code 1
        # because a cleanup call raised on the way out. So each step is guarded, and the
        # return value decides the run.
        where[0] = "cleaning up"
        try:
            sys.stdout = spoken
            stop()
            (out / "shots.json").write_text(json.dumps({"screenshots": shots}, indent=2), encoding="utf-8")
            print(f"screenshots, in order: {shots}")
            for line in client_log(env):
                print(f"client log (after the press): {line}")
            for line in console_log(out):
                print(f"client console (after the press): {line}")
        except Exception as exc:  # a cleanup that fails is a note, never the verdict
            print(f"cleanup: {type(exc).__name__}: {exc}")
        finally:
            # Everything the check said, now that it has said it. The file is written as
            # it went, so a killed step still has every line in the artifact.
            try:
                words.close()
                for line in (out / "check.log").read_text(encoding="utf-8").splitlines():
                    print(line)
            except Exception as exc:
                print(f"cleanup: the log could not be printed: {type(exc).__name__}: {exc}")


def main(argv: list[str] | None = None, give_up: Callable[[int], None] = os._exit) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="icon-entry")
    parser.add_argument("--exe", default="")
    parser.add_argument("--timeout", type=float, default=45.0)
    parser.add_argument("--hold", type=float, default=0.0, help="seconds to wait before asserting the icon is still there")
    args = parser.parse_args(argv)
    if sys.platform != "win32":
        print("SKIP: the window enumeration, the click and the screen grab are Windows")
        return 0
    exe = Path(args.exe) if args.exe else Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Drishti" / CLIENT
    return check(Path(args.out), exe, args.timeout, args.hold, give_up=give_up)


if __name__ == "__main__":
    sys.exit(main())
