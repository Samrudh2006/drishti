"""The page's frames, from one real run on a real Windows desktop.

Each frame is a full-desktop capture, taken while a real session ran: the pill is
our own indicator window on that desktop, the windows are real windows, and the
text in them is there because the product typed it.

This script only runs on Windows, because it drives a real screen. It reuses the
capture, pill and brain helpers from windows_engine_session.py, which is the
script the engine matrix already runs.

What each frame is meant to show, and what it cannot show, is written into the
report this script prints. A frame whose pill state was forced rather than
produced by a task is named as forced: the picture must not claim more than the
run did.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import asyncio
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import windows_engine_session as base  # noqa: E402 - the CI script next door

# One line per task. The brain replays the plan from its first line for every
# task it makes, so a plan that names two steps runs both twice when one
# utterance becomes two tasks: the frames then show "open Notepad" twice, which
# reads as a broken product. Each utterance gets the one line it should run.
# Every plan ends with `done`: a plan that stops without it never finishes, so the
# brain keeps running the last line and types the sentence over itself. The last
# run typed it six times and stopped on max_turns.
OPEN_PLAN = 'open "Notepad"\ndone "opened it"\n'
TYPE_PLAN = 'type "release notes, first draft"\ndone "typed the first line"\n'
# A real page with real content on it: a blank white page is a real capture of
# nothing, and the hero frame is the first thing anyone sees.
SEARCH_URL = "https://en.wikipedia.org/wiki/Hyderabad"
SEARCH_PLAN = f'open "chrome {SEARCH_URL}"\ndone "opened the page in Chrome"\n'
FAIL_PLAN = 'open "nosuchapp.exe"\ndone "opened it"\n'

# The hero: four short lines in a real Notepad, typed by the product one line at a
# time. A line break is a key, not a character - an edit control ignores a newline
# inside typed text - so the plan presses Enter between the lines. Unlike the other
# plans this one is not one line per task: the whole of it is one task, which is
# what the engine runs when it has shown a plan and been given the go.
HERO_LINES = (
    "release notes, draft",
    "the pill shows the plan",
    "then the queue behind it",
    "next: the hand-run",
)
HERO_PLAN = (
    'open "Notepad"\n'
    f'type "{HERO_LINES[0]}"\npress return\n'
    f'type "{HERO_LINES[1]}"\npress return\n'
    f'type "{HERO_LINES[2]}"\npress return\n'
    f'type "{HERO_LINES[3]}"\n'
    'done "typed four lines into Notepad"\n'
)
# Three instructions in one breath: the splitter makes three tasks, the first runs
# and two wait behind it, which is the pill's "then 2 more" row.
HERO_UTTERANCE = "open Notepad, then type the release notes, then save them as notes.txt"


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


BROWSER_CLASSES = ("Chrome_WidgetWin_1", "MozillaWindowClass")


def _user32() -> Any:
    """user32 with the argument types set, so a 64-bit handle cannot overflow."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    return user32


def _window_callback(fn: Any) -> Any:
    import ctypes
    from ctypes import wintypes

    prototype = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
    return prototype(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)(fn)


def _window_text(user32: Any, hwnd: Any) -> str:
    import ctypes

    length = int(user32.GetWindowTextLengthW(hwnd))
    if length <= 0:
        return ""
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def hide_foreign_windows(keep: tuple[str, ...] = ()) -> list[str]:
    """Minimise every window this run did not open, before the shutter.

    A frame that shows the runner's own console advertises the machine that took
    the photo, which is the one thing a real capture must never do. Only the
    windows the product opened - and the pill - may be in frame.

    An empty keep list minimises nothing. A lookup that failed would otherwise
    empty the whole desktop, and an empty desktop is a frame that lies about the
    product: a bad frame is better than a false one.
    """
    words = [word for word in keep if word]
    if not words:
        return []
    user32 = _user32()
    sw_minimize = 6
    hidden: list[str] = []

    def callback(hwnd: Any, _param: Any) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        title = _window_text(user32, hwnd)
        if not title:
            return True
        if any(word.lower() in title.lower() for word in words):
            return True
        user32.ShowWindow(hwnd, sw_minimize)
        hidden.append(title)
        return True

    user32.EnumWindows(_window_callback(callback), 0)
    return hidden


def browser_window(timeout: float = 20.0) -> str:
    """The title of the browser window that is on screen, found by window class.

    The actor's title lookup runs once, three seconds after the launch, and a
    browser can appear later than that: Chrome starts, hands off to an existing
    process, and paints after. So the window is found the way Windows names it,
    by the class Chrome and Edge both register, and the search is allowed to take
    longer than one look.
    """
    user32 = _user32()
    deadline = time.time() + timeout
    while time.time() < deadline:
        found: list[str] = []

        def callback(hwnd: Any, _param: Any, found: list[str] = found) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            import ctypes

            buffer = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, buffer, 256)
            if buffer.value not in BROWSER_CLASSES:
                return True
            title = _window_text(user32, hwnd)
            if title:
                found.append(title)
            return True

        user32.EnumWindows(_window_callback(callback), 0)
        if found:
            return found[0]
        time.sleep(0.5)
    return ""


def capture(out: Path, name: str, keep: tuple[str, ...] = ()) -> dict[str, Any]:
    """Save the whole desktop, unmodified, and say whether it is a real picture."""
    hidden = hide_foreign_windows(keep)
    frame = base.capture_desktop(size=None)
    path = out / name
    saved = base.save_frame(frame, path)
    return {
        "file": name,
        "saved": bool(saved),
        "bytes": path.stat().st_size if path.exists() else 0,
        **({"minimised": hidden} if hidden else {}),
    }


class LivePill:
    """The pill on the desktop, painted from the session's own events.

    Its running step is a line the engine sent and its tick is the client's
    acknowledgement, so the frame shows what the task did. When the pill cannot be
    opened on this machine, every method is a no-op and the report says so.
    """

    def __init__(self) -> None:
        from drishti.pill.feed import PillFeed
        from drishti.pill.win import open_pill

        self.feed = PillFeed()
        # The panel says which mode the run is in, so it is told the mode the
        # harness actually asked the brain for. A panel that says "Dry run" over a
        # session that is typing into Notepad is the kind of claim these frames
        # exist not to make.
        self.feed.model.set_mode(base.SESSION_MODE)
        self.window = open_pill()
        self.notes: list[str] = []
        if self.window is None:
            self.notes.append("the pill window could not be opened on this machine")

    def rest(self) -> None:
        """Paint the panel with nothing running: the state a person sees most.

        A fresh feed with no task and no step, painted by the product's own
        renderer into the product's own window. The frame says so: no task ran
        for it, and it does not claim one did.
        """
        from drishti.pill.feed import PillFeed

        self.feed = PillFeed()
        self.feed.model.set_mode(base.SESSION_MODE)
        self.paint()

    def pill_width(self) -> int:
        """The pill's width, for anything that has to keep out of its way."""
        from drishti.pill.theme import PillTheme

        return PillTheme().px_width

    def reset(self) -> None:
        """Start a scenario clean: no step, no tick and no queue from the last one.

        The pill is one window for the whole run, so its feed has to be replaced
        between scenarios or the next frame shows the previous task's ticks.
        """
        from drishti.pill.feed import PillFeed

        self.feed = PillFeed()
        self.paint()

    def paint(self) -> None:
        if self.window is None:
            return
        from drishti.pill import draw

        try:
            self.window.show(draw.render(self.feed.model))
        except Exception as exc:  # a pill that will not paint must not end the run
            self.notes.append(f"paint failed: {type(exc).__name__}: {exc}")

    def watch(self, harness: Any, stop: threading.Event) -> None:
        """Repaint whenever the session sends a line or the client answers one."""
        seen_commands = 0
        seen_steps = 0
        seen_plans = 0
        seen_errors = 0
        seen_done = 0
        while not stop.is_set():
            commands = harness.result.commands
            steps = harness.result.steps
            plans = harness.result.plans
            changed = False
            while seen_plans < len(plans):
                # A plan the engine showed before acting: the pill displays the
                # model's own steps, with nothing marked running yet.
                self.feed.plan_shown([str(item) for item in plans[seen_plans].get("steps") or []])
                seen_plans += 1
                changed = True
            while seen_commands < len(commands):
                self.feed.command(str(commands[seen_commands].get("line", "")))
                seen_commands += 1
                changed = True
            while seen_steps < len(steps):
                self.feed.result(bool(steps[seen_steps].get("ok")))
                seen_steps += 1
                changed = True
            done_now = sum(1 for task in getattr(harness.result, "tasks", []) if task.get("state") == "done")
            if done_now > seen_done and seen_errors == len(harness.result.errors):
                # A task that finished ends on the pill too: every step ticked, the
                # closing `done` step included, so the frame shows a finished task.
                self.feed.finished(ok=True)
                seen_done = done_now
                changed = True
            errors = harness.result.errors
            while seen_errors < len(errors):
                # A task that ends in an error ends on the pill too, with the reason:
                # a pill that keeps saying it is running after the task has given up
                # tells the person something that is no longer true.
                item = errors[seen_errors]
                self.feed.failed(str(item.get("message") or item.get("code") or "the task failed"))
                seen_errors += 1
                changed = True
            if changed:
                self.paint()
            time.sleep(0.05)

    def close(self) -> None:
        if self.window is not None:
            try:
                self.window.close()
            except Exception:
                pass


def stop(proc: subprocess.Popen[bytes] | None, log: Any) -> None:
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    if log is not None:
        log.close()


def element_tree_console(out: Path) -> dict[str, Any]:
    """Run the real element dump, then photograph its output in a real console.

    The command runs first and its own stdout is what the console shows: if the
    dump cannot read the tree (no uiautomation, no window), this frame is not
    evidence and says so instead of photographing an error.
    """
    out = out.resolve()
    dump = out / "tree.json"
    text = out / "elements.txt"
    run = subprocess.run(  # noqa: S603 - a fixed command with fixed arguments
        [sys.executable, "-m", "drishti", "elements", "--dump", str(dump), "--max-lines", "40"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    # The dump writes the tree and prints a one-line summary; the numbered
    # vocabulary the page is meant to show comes from reading that tree back.
    shown = subprocess.run(  # noqa: S603 - a fixed command with fixed arguments
        [sys.executable, "-m", "drishti", "elements", "--from-json", str(dump), "--max-lines", "40"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    text.write_text(
        (run.stdout or "") + (run.stderr or "") + "\n" + (shown.stdout or "") + (shown.stderr or ""), encoding="utf-8"
    )
    ok = (
        run.returncode == 0
        and shown.returncode == 0
        and dump.exists()
        and dump.stat().st_size > 0
        and bool((shown.stdout or "").strip())
    )
    shot: dict[str, Any] = {
        "file": "shot-06-element-tree.png",
        "window": "cmd.exe console showing the dump's own output",
        "ran": "drishti elements --dump on the live Windows UI tree, then its output shown in a console",
        "pill": "none: this frame is a console, not the pill",
        "real": "the console window is real and the text is the command's own output, not re-rendered by us",
        "exit": run.returncode,
    }
    if not ok:
        shot.update({"saved": False, "bytes": 0, "why": f"the element dump failed: {text.read_text()[:300]}"})
        return shot
    # A console of its own, made by CreateProcess rather than by `start`: start
    # re-parses the quoting, and the path it was handed came out as
    # "The filename, directory name, or volume label syntax is incorrect."
    # `type` and the path are separate arguments. As one string it contains a
    # space, so subprocess quotes the whole thing and the console is handed a
    # command line whose quotes are doubled - which Windows answers with "The
    # filename, directory name, or volume label syntax is incorrect."
    proc = subprocess.Popen(  # noqa: S603 - fixed command, fixed arguments
        ["cmd.exe", "/k", "type", str(text)],
        close_fds=True,
        cwd=str(ROOT),
        creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
    )
    time.sleep(6.0)
    shot.update(capture(out, "shot-06-element-tree.png", keep=("cmd.exe", "Administrator:")))
    proc.terminate()
    return shot


def plan_module_steps(text: str) -> list[str]:
    """The steps the pill will show for this plan, read the way the engine reads it."""
    from drishti.engine import plan as plan_module

    return plan_module.steps(text)


def ticks_from_another_task(result: dict[str, Any], feed: Any) -> list[str]:
    """Ticks on the pill that this scenario never sent.

    Each frame's pill must show that frame's own task: its own lines and the plan
    the engine showed for it. A tick from anywhere else means the feed was carried
    over from the scenario before, and a frame like that claims work the product
    did not do in it.
    """
    own = {str(line) for line in result.get("lines") or []}
    for plan in result.get("plans") or []:
        # A plan may arrive as the steps or as the plan's own text, one line each.
        steps = plan if isinstance(plan, (list, tuple)) else str(plan).splitlines()
        own |= {str(step).strip() for step in steps if str(step).strip()}
    return [tick for tick in feed.ticked() if tick not in own]


def display_scale(pill_width: int) -> str:
    """What scale this desktop runs at, and so how big the pill really is.

    The pill is drawn at its theme's size in device-independent pixels. On a 125%
    display those 420 pixels are either 525 physical ones (a DPI-aware process) or
    420 physical ones stretched by Windows (an unaware one, which also softens the
    text). The frame cannot say which it got by looking at it, so the run asks.
    """
    import ctypes

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)  # type: ignore[attr-defined]
        try:
            dpi = int(user32.GetDpiForSystem())
        except Exception:
            hdc = user32.GetDC(None)
            dpi = int(gdi32.GetDeviceCaps(hdc, 88))  # LOGPIXELSX
            user32.ReleaseDC(None, hdc)
        aware = -1
        try:
            value = ctypes.c_int()
            ctypes.WinDLL("shcore").GetProcessDpiAwareness(None, ctypes.byref(value))
            aware = int(value.value)  # 0 unaware, 1 system, 2 per-monitor
        except Exception:
            aware = -1
    except Exception as exc:  # a machine that will not answer is reported, not assumed
        return f"display scale: could not be read ({type(exc).__name__}: {exc})"
    scale = dpi / 96
    drawn = pill_width if aware != 0 else int(round(pill_width * scale))
    how = (
        "scaled by Windows (this process is DPI unaware, so the pill's text is stretched)"
        if aware == 0
        else "drawn 1:1, text at 100%"
    )
    return (
        f"display scale: {dpi} dpi, {scale:.2f}x, process DPI awareness {aware} ({how}); "
        f"pill {pill_width}px drawn, {drawn}px on the desktop"
    )


DESKTOP_COLOUR = (38, 40, 44)  # a flat dark slate: not photographic, not blue, no logo


def neutral_desktop(out: Path) -> dict[str, str]:
    """A plain wallpaper and no desktop icons, set the way Windows sets them.

    The hosted runner's desktop is a bright default wallpaper with a stranger's
    installed apps down the left edge - a borrowed dev VM, which is the first thing
    anyone sees behind the product. Both are display settings, not retouching: the
    wallpaper is set through SystemParametersInfoW and the icons through the
    shell's own HideIcons setting plus the shell's own toggle.
    """
    from PIL import Image

    notes: dict[str, str] = {}
    image = out / "wallpaper.png"
    Image.new("RGB", (64, 64), DESKTOP_COLOUR).save(image)
    import ctypes

    user32 = _user32()
    user32.SystemParametersInfoW.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_uint]
    spi_setdeskwallpaper = 0x0014
    spif_update_ini, spif_send_change = 0x01, 0x02
    ok = user32.SystemParametersInfoW(
        spi_setdeskwallpaper, 0, str(image.resolve()), spif_update_ini | spif_send_change
    )
    notes["wallpaper"] = f"{DESKTOP_COLOUR} via SystemParametersInfoW: {'set' if ok else 'refused'}"

    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced",
            0,
            winreg.KEY_READ | winreg.KEY_SET_VALUE,
        )
        with key:
            was, _ = winreg.QueryValueEx(key, "HideIcons")
            winreg.SetValueEx(key, "HideIcons", 0, winreg.REG_DWORD, 1)
        # The shell reads that value at start, so it covers the next session; the
        # toggle for this one is sent by hide_desktop_icons(), which also reads the
        # result back out of a frame. The toggle is a flip, not a set, so there is
        # exactly one place that sends it.
        notes["icons"] = f"HideIcons was {int(was)}, now 1; the toggle is sent and checked separately"
    except Exception as exc:
        notes["icons"] = f"could not be set ({type(exc).__name__}: {exc})"
    return notes


def desktop_is_plain(frame: bytes, region: tuple[int, int, int, int] | None = None) -> str:
    """Read a corner of the frame back and say whether the desktop there is the flat colour.

    This is the check that the wallpaper really changed, taken from the saved
    desktop rather than from the call's return value: the corner the window does
    not reach should be the colour that was set, within a couple of levels.
    """
    from io import BytesIO

    from PIL import Image

    image = Image.open(BytesIO(frame)).convert("RGB")
    box = region or (0, 0, 240, 80)
    pixels = list(image.crop(box).getdata())
    count = len(pixels) or 1
    mean = tuple(round(sum(p[i] for p in pixels) / count) for i in range(3))
    close = all(abs(mean[i] - DESKTOP_COLOUR[i]) <= 6 for i in range(3))
    return f"desktop corner {box} reads {mean}, {'the flat colour that was set' if close else 'not the colour that was set'}"


def watermark_box(frame: bytes) -> tuple[int, int, int, int] | None:
    """Where the hosted runner's test-mode watermark is, found in a real frame.

    Both hosted images boot with test signing on and the shell paints a block of
    white text in the bottom-right of the desktop. It is desktop text, so a real
    window in front of it hides it - but first the frame has to say where it is,
    rather than a hard-coded guess. This looks for the brightest text in the
    bottom-right quadrant of the desktop and returns its bounding box.
    """
    from io import BytesIO

    from PIL import Image

    image = Image.open(BytesIO(frame)).convert("RGB")
    width, height = image.size
    left, top = int(width * 0.55), int(height * 0.78)
    crop = image.crop((left, top, width, height))
    pixels = crop.load()
    xs: list[int] = []
    ys: list[int] = []
    for y in range(crop.size[1]):
        for x in range(crop.size[0]):
            r, g, b = pixels[x, y]
            if r > 190 and g > 190 and b > 190:
                xs.append(x)
                ys.append(y)
    if not xs:
        return None
    return (left + min(xs), top + min(ys), left + max(xs), top + max(ys))


def place_window(hwnd: int, rect: tuple[int, int, int, int]) -> str:
    """Put a real window at a rectangle, without taking focus.

    Arranging the desktop for the photograph is the same class of work as choosing
    its resolution: the window is still the product's own window, drawn by Windows,
    and nothing inside it is touched. This is here so a real window can sit in
    front of the runner's desktop watermark instead of the watermark being cropped
    or painted out afterwards.
    """
    import ctypes
    from ctypes import wintypes

    user32 = _user32()
    user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
    ]
    left, top, right, bottom = rect
    swp_noactivate, swp_showwindow = 0x0010, 0x0040
    ok = user32.SetWindowPos(
        wintypes.HWND(hwnd),
        wintypes.HWND(0),  # HWND_TOP
        int(left),
        int(top),
        int(right - left),
        int(bottom - top),
        swp_noactivate | swp_showwindow,
    )
    return f"placed at ({left},{top})-({right},{bottom}), {right - left}x{bottom - top}: {'ok' if ok else 'refused'}"


def window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """A real window's own rectangle, so it can be moved without being resized."""
    import ctypes
    from ctypes import wintypes

    rect = wintypes.RECT()
    if _user32().GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
        return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
    return None


def find_window_class(class_name: str, timeout: float = 20.0) -> int:
    """The first visible top-level window of a class, or 0.

    Windows names its own windows by class, which is a stable name where a title
    is whatever the window happens to be showing: an Explorer window is a
    CabinetWClass whether it is showing a folder, a drive or the desktop.
    """
    import ctypes
    from ctypes import wintypes

    user32 = _user32()
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    deadline = time.time() + timeout
    while time.time() < deadline:
        found: list[int] = []

        def callback(hwnd: Any, _param: Any, found: list[int] = found) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            buffer = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, buffer, 64)
            if buffer.value == class_name:
                found.append(int(hwnd))
                return False
            return True

        user32.EnumWindows(enum_proc(callback), 0)
        if found:
            return found[0]
        time.sleep(0.4)
    return 0


def open_explorer(folder: Path) -> tuple[int, str]:
    """A real Explorer window on a real folder.

    The corner of the runner's desktop that carries the test-mode block is covered
    by Windows' own file window, not by the Notepad the product is typing into:
    the picture then shows the product's window where a person would put it, and a
    window that belongs on that desktop in the corner it occupies. Arranging the
    desktop is not drawing on it - the window, its icons and its text are all real.
    """
    try:
        subprocess.Popen(["explorer.exe", str(folder)])
    except OSError as exc:
        return 0, f"explorer.exe did not start ({type(exc).__name__}: {exc})"
    hwnd = find_window_class("CabinetWClass", timeout=25.0)
    if not hwnd:
        return 0, "no Explorer window appeared within 25s"
    time.sleep(0.8)  # it paints its contents after the frame exists
    return hwnd, "opened"


def explorer_rect(
    box: tuple[int, int, int, int], screen: tuple[int, int], work_bottom: int, pill_width: int = 420
) -> tuple[int, int, int, int]:
    """Where the Explorer window sits: the bottom right corner, over the block.

    It reaches the right and bottom edges - the corner the runner's watermark
    occupies - and starts above and left of the block, so the whole block is behind
    it and the rest of the desktop is still desktop. Its top is high enough that it
    is a window with a shape rather than a strip along the bottom edge.

    Its left edge is also kept clear of the pill. The pill is the product's own
    panel, centred with its own margin, and the window that hides the watermark
    must not be the thing that clips it: on a 1600 desktop the pill ends at 1010,
    and a window anchored to the block alone started at 992 and cut the "+4 more"
    line off its right end.
    """
    width, height = screen
    want_h = max(int(height * 0.42), (box[3] - box[1]) + 120)
    top = min(box[1] - 60, height - want_h)
    pill_right = (width + pill_width) // 2
    # as far left as the block allows, but never into the pill
    left = min(box[0] - 24, width - max(int(width * 0.3), (box[2] - box[0]) + 80))
    left = max(left, pill_right + 30)
    return (max(0, left), max(0, top), width, max(work_bottom, height))


def place_notepad(hwnd: int, screen: tuple[int, int], explorer: tuple[int, int, int, int]) -> str:
    """Move Notepad to the upper left at the size it opened at.

    Natural size is the point: a window the product opened, at the size Windows
    gave it, in the corner a person would put it. The only change made to it is
    the one the composition forces - it is narrowed or shortened if its own size
    would run into the Explorer window - and that change is reported.
    """
    own = window_rect(hwnd) or (0, 0, 800, 600)
    natural_w, natural_h = own[2] - own[0], own[3] - own[1]
    x, y = 40, 40
    max_w = max(360, explorer[0] - 24 - x)
    max_h = max(240, screen[1] - 24 - y)
    placed_w, placed_h = min(natural_w, max_w), min(natural_h, max_h)
    note = f"natural size {natural_w}x{natural_h}"
    if (placed_w, placed_h) != (natural_w, natural_h):
        note += (
            f", narrowed to {placed_w}x{placed_h} on purpose so the Explorer window can have its corner: "
            "a slightly smaller Notepad reads better than one a window is cutting into"
        )
    return f"{place_window(hwnd, (x, y, x + placed_w, y + placed_h))} ({note})"


def _desktop_size() -> tuple[int, int]:
    """The desktop this process is drawing on, in physical pixels."""
    try:
        user32 = _user32()
        return (int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1)))
    except Exception:
        return (1366, 768)


def _work_bottom(screen_height: int) -> int:
    """The bottom of the work area: the desktop without the taskbar."""
    import ctypes
    from ctypes import wintypes

    try:
        rect = wintypes.RECT()
        if _user32().SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
            return int(rect.bottom)
    except Exception:
        pass
    return int(screen_height)


def make_process_dpi_aware() -> str:
    """Draw in real pixels, whatever scale the runner runs at.

    A DPI-unaware process is handed logical pixels and Windows stretches them to
    the desktop's scale, which softens the pill's text and puts the frame's
    coordinates in a different space from the window's. Setting awareness before
    any window exists removes the whole class of problem; at 96 dpi it changes
    nothing at all.
    """
    import ctypes

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return "per-monitor v2"
    except Exception:
        pass
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)  # type: ignore[attr-defined]
        return "per-monitor"
    except Exception:
        pass
    return "could not be set, so Windows will scale this process"


def hide_desktop_icons() -> str:
    """Turn the desktop's icons off, on the window that actually owns them.

    HideIcons is the stored setting, which the shell reads when it starts, so it is
    written for the next session. The toggle is what changes this one, and it has
    to reach the window that owns the icon view: Progman on some builds, a WorkerW
    on others. Sending it to Progman alone is why the icons were still on screen
    in the last frame while the registry said they were hidden.
    """
    import ctypes
    from ctypes import wintypes

    notes: list[str] = []
    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\Advanced",
            0,
            winreg.KEY_READ | winreg.KEY_SET_VALUE,
        )
        with key:
            was, _ = winreg.QueryValueEx(key, "HideIcons")
            winreg.SetValueEx(key, "HideIcons", 0, winreg.REG_DWORD, 1)
        notes.append(f"HideIcons was {int(was)}, now 1")
    except Exception as exc:
        notes.append(f"HideIcons could not be written ({type(exc).__name__}: {exc})")

    user32 = _user32()
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowExW.restype = wintypes.HWND
    user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.SendMessageW.argtypes = [wintypes.HWND, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]

    progman = user32.FindWindowW("Progman", None)
    target = progman
    if not user32.FindWindowExW(progman, None, "SHELLDLL_DefView", None):
        found: list[int] = []
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def callback(hwnd: Any, _param: Any, found: list[int] = found) -> bool:
            if user32.FindWindowExW(hwnd, None, "SHELLDLL_DefView", None):
                found.append(int(hwnd))
                return False
            return True

        user32.EnumWindows(enum_proc(callback), 0)
        if found:
            target = wintypes.HWND(found[0])
            notes.append("the icon view is hosted on a WorkerW window")
    if not target:
        notes.append("no window owns the desktop icons, so the toggle was not sent")
        return "; ".join(notes)
    user32.SendMessageW(target, 0x0111, 0x7402, 0)  # WM_COMMAND, toggle desktop icons
    notes.append("toggle sent")
    return "; ".join(notes)


def desktop_colour(frame: bytes, screen: tuple[int, int]) -> tuple[int, int, int]:
    """The desktop's own colour, read from a strip no window is in yet.

    The colour that was asked for is not the colour that lands - the last run set
    (38,40,44) and the desktop rendered (50,52,56) - so the checks compare against
    what the desktop really is rather than what it was told to be.
    """
    from io import BytesIO

    from PIL import Image

    image = Image.open(BytesIO(frame)).convert("RGB")
    strip = image.crop((120, 0, max(200, screen[0] - 120), 60))
    pixels = list(strip.getdata())
    ordered = sorted(pixels, key=lambda p: sum(p))
    return ordered[len(ordered) // 2]


def icons_hidden(frame: bytes, screen: tuple[int, int]) -> str:
    """Whether the desktop's left column is empty, read from the frame itself.

    The icons are the runner's own clutter - a borrowed machine's browsers and
    game launchers down the left edge - and a frame that ships them advertises the
    machine that took the photo. Read from the pixels, not from the registry: the
    last run's registry said hidden and the frame showed them.
    """
    from io import BytesIO

    from PIL import Image

    image = Image.open(BytesIO(frame)).convert("RGB")
    strip = image.crop((0, 0, 38, max(1, screen[1] - 140)))
    pixels = list(strip.getdata())
    ordered = sorted(sum(p) / 3.0 for p in pixels)
    background = ordered[len(ordered) // 2]
    busy = sum(1 for p in pixels if sum(p) / 3.0 > background + 12)
    share = 100.0 * busy / max(1, len(pixels))
    verdict = "hidden" if share < 6.0 else "still on the desktop"
    return f"left column: {share:.1f}% of it is not wallpaper, so the icons are {verdict}"


def restart_shell() -> str:
    """Start the shell again, so the HideIcons it reads at start takes effect.

    The toggle is a flip, and on the windows-2022 image it did not take: the
    registry said hidden and the frame still showed the runner's launchers. The
    stored value is what the shell applies when it starts, so it is started again.
    Done before any window of this run exists, so nothing the product owns is
    closed by it, and the frame is read afterwards either way.
    """
    try:
        subprocess.run(
            ["taskkill", "/F", "/IM", "explorer.exe"], capture_output=True, text=True, timeout=30
        )
        time.sleep(2.0)
        subprocess.Popen(["explorer.exe"])
    except Exception as exc:
        return f"the shell could not be restarted ({type(exc).__name__}: {exc})"
    time.sleep(4.0)
    return "the shell was restarted so the stored HideIcons takes effect"


def close_notepad() -> str:
    """Close a Notepad an earlier scenario left open, so the hero starts clean.

    The last run's hero typed its first line into the window the typing scenario
    had left behind, so the frame read "release notes, first draftrelease notes,
    draft": two scenarios' text in one document, and a line no single task typed.
    taskkill rather than WM_CLOSE, because Notepad asks about unsaved text and a
    modal dialog in front of the frame would be worse than the stale window.
    """
    try:
        done = subprocess.run(
            ["taskkill", "/F", "/IM", "notepad.exe"], capture_output=True, text=True, timeout=30
        )
    except Exception as exc:
        return f"notepad could not be closed ({type(exc).__name__}: {exc})"
    time.sleep(1.0)
    return (
        "closed the Notepad an earlier scenario left open"
        if done.returncode == 0
        else "no Notepad was open from an earlier scenario"
    )


def watermark_text_pixels(baseline: bytes, box: tuple[int, int, int, int]) -> tuple[list[int], int]:
    """Where the watermark's own letters are, found by looking at the text.

    The block is light text on a plain desktop, so the letters are the pixels that
    are clearly brighter than the block's own background. That mask is the thing a
    check has to carry into the frame. The desktop colour is not: it changed
    between the baseline and the frame of the last run, from (38,40,44) to
    (50,52,56), and a comparison of every pixel passed on that change while every
    word of the watermark was still on screen.
    """
    from io import BytesIO

    from PIL import Image

    values = list(Image.open(BytesIO(baseline)).convert("L").crop(box).getdata())
    ordered = sorted(values)
    background = ordered[len(ordered) // 2]
    return [index for index, value in enumerate(values) if value >= background + 30], background


def watermark_check(
    baseline: bytes,
    box: tuple[int, int, int, int] | None,
    path: Path,
    window: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Whether the runner's watermark is really gone from the saved frame.

    Two questions, and each is answered by the thing that can answer it.

    Is a real window in front of the block? That is window_covers(), read from
    Windows at shutter time. It is not inferred from pixels. The colour test that
    used to stand here called run 126's frame 80% covered and failed it, because a
    dark-themed Explorer window and a dark desktop are the same colour: a proxy
    signal standing in for the fact, which is the same defect as the baseline
    comparison one layer in.

    Is any of the watermark's own text still legible? That is the block re-read
    from the saved frame, with the watermark's own letters - the pixels that are
    clearly brighter than the baseline block's background - compared against the
    frame's own background. Colour is the right signal for that question, and only
    that question.
    """
    from PIL import Image

    if box is None:
        return {"clean": True, "verdict": "no watermark text was found in the baseline frame"}
    if not path.exists():
        return {"clean": False, "verdict": f"the frame was not saved at {path.name}, so the block could not be re-read"}
    letters, _ = watermark_text_pixels(baseline, box)
    if not letters:
        return {"clean": True, "verdict": "the block held no text brighter than its own background"}
    grey = list(Image.open(path).convert("L").crop(box).getdata())
    ordered = sorted(grey)
    background = ordered[len(ordered) // 2]
    still = sum(1 for index in letters if grey[index] >= background + 30)
    share = 100.0 * still / len(letters)
    if share >= 5.0:
        return {
            "clean": False,
            "verdict": (
                f"the watermark is still legible: {still} of {len(letters)} of its own pixels "
                f"still read as text ({share:.1f}%)"
            ),
        }
    if window is None:
        return {"clean": False, "verdict": "no window was placed over the block, so nothing is known to cover it"}
    if not window.get("ok"):
        return {
            "clean": False,
            "verdict": f"no window is in front of the block: {window.get('note', 'no answer from Windows')}",
        }
    return {
        "clean": True,
        "verdict": (
            f"clean: {window.get('note', 'a window covers the block')}, and {share:.1f}% of the "
            "watermark's own pixels still read as text"
        ),
    }


def window_covers(hwnd: int, box: tuple[int, int, int, int]) -> dict[str, Any]:
    """Whether the window we placed is still on screen and still over the block.

    The report can say a window was placed and the frame can show wallpaper: that
    is exactly what the last run did. So the answer is read back from Windows at
    shutter time, and the pixels are checked separately by watermark_check.
    """
    if not hwnd:
        return {"ok": False, "note": "no window was placed"}
    user32 = _user32()
    if not user32.IsWindow(hwnd):
        return {"ok": False, "note": "the window no longer exists"}
    if not user32.IsWindowVisible(hwnd):
        return {"ok": False, "note": "the window exists but is hidden or minimised"}
    rect = window_rect(hwnd)
    if rect is None:
        return {"ok": False, "note": "the window's rectangle could not be read"}
    over = rect[0] <= box[0] and rect[1] <= box[1] and rect[2] >= box[2] and rect[3] >= box[3]
    if not over:
        return {"ok": False, "note": f"the window is at {rect}, which does not cover the block {box}"}
    return {"ok": True, "note": f"on screen at {rect}, over the block {box}"}


async def report_front(harness: Any, app: str) -> None:
    """Tell the brain which app is in front, the way a real client does.

    LITERAL, not a query: the harness already knows which app the scenario drives,
    so it states it. A real client has to ask Windows (the foreground window), and
    that client-side report is separate work; this literal must not be read as
    evidence that the real client sends one.
    """
    await harness.send("client.state", {"held": [], "frontmost_app": app})


async def pump_with_go(harness: Any, seconds: float, stop_when: Any = None) -> Any:
    """Pump the session, answering every plan the engine shows with a go.

    A shown plan waits for an answer, so a pump that never answered would sit on
    the plan until the run timed out and photograph nothing. The go is sent after
    the plan has arrived, so the frame still shows a plan the engine asked for.
    """
    approved = len(harness.result.plans)
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        await harness.pump(seconds=0.25, stop_when=stop_when)
        answered = 0
        while approved < len(harness.result.plans):
            await harness.approve_plan()
            approved += 1
            answered += 1
        if answered:
            # A plan was answered this pass, so the task has to run it before
            # anything is settled: a task that is "stopped, waiting for a go"
            # satisfies the stop condition, and breaking here ended the pump with
            # the plan shown, the go sent, and no line ever run.
            continue
        if stop_when is not None and stop_when(harness.result):
            break
    return harness.result


def hero_problems(hero_run: dict[str, Any], feed: Any) -> list[str]:
    """Everything wrong with the hero frame, in sentences.

    A function rather than an if-chain in main() so that a key the frame did not
    produce is one more sentence instead of a KeyError after the frames have
    already been taken: a run that crashes on its own summary loses the report it
    was about to write, which is what happened on run 124.
    """
    try:
        stray = ticks_from_another_task(hero_run, feed)
        if stray:
            return [f"the pill is showing another task's ticks: {stray}"]
        if not hero_run["typed"]:
            return [f"the four typed lines are not all in Notepad: {hero_run['window_text']!r}"]
        if not hero_run["plans"]:
            return ["the engine showed no plan, so the pill has none to show"]
        if len(hero_run["queue"]) < 2:
            return [f"nothing was queued behind the task: {hero_run['states']}"]
        problems: list[str] = []
        watermark = hero_run["watermark"]
        if not watermark.get("clean"):
            problems.append(str(watermark.get("verdict") or "the watermark check produced no verdict"))
        icons = str(hero_run.get("icons", ""))
        if "hidden" not in icons:
            problems.append(f"the runner's own desktop icons are in the frame: {icons}")
        window = hero_run.get("explorer_window") or {}
        if not window.get("ok"):
            problems.append(
                f"the window that was meant to cover the watermark block: {window.get('note', 'no answer')}"
            )
        return problems
    except Exception as exc:
        return [f"the hero frame could not be judged ({type(exc).__name__}: {exc})"]


async def hero(url: str, plan_file: Path, out: Path, live: Any) -> dict[str, Any]:
    """The frame on the page: four real typed lines, the real plan, the real queue.

    The shutter is not a sleep: it fires on the moment the last typed line is in
    Notepad, the one moment the frame can show all three things at once - text on
    the screen, a plan on the pill, and instructions still waiting behind it. It is
    taken here, with the harness still open, because the queue is only in the pill
    for as long as the first task is the running one.
    """
    from drishti.client.dispatch import desktop_actor
    from drishti.harness import Harness

    actor = desktop_actor(sys.platform)
    live.reset()
    harness = Harness(url, mode="background", platform="windows", actor=actor, target_app="Notepad")
    await harness.open()
    await report_front(harness, "Notepad")
    stop_watching = threading.Event()
    watcher = threading.Thread(target=live.watch, args=(harness, stop_watching), daemon=True)
    watcher.start()

    def typed(_result: Any = None) -> bool:
        text = actor.read_text() if actor is not None else None
        return bool(text) and HERO_LINES[-1] in str(text)

    try:
        # A Notepad left open by the typing scenario is the document the product's
        # "open Notepad" would type into, which is how the last frame came to read
        # "release notes, first draftrelease notes, draft": two scenarios in one
        # document, and a line no single task typed.
        stale = close_notepad()
        frame = base.capture_desktop()
        # Before anything opens: where the runner's desktop watermark is, measured
        # on this desktop rather than assumed.
        baseline = base.capture_desktop(size=None)
        box = watermark_box(baseline)
        desktop = neutral_desktop(out)
        time.sleep(1.5)  # the shell repaints the wallpaper
        plain = desktop_is_plain(base.capture_desktop(size=None))
        screen = _desktop_size()
        desktop_rgb = desktop_colour(base.capture_desktop(size=None), screen)
        icons_note = hide_desktop_icons()
        time.sleep(1.2)  # the shell repaints the desktop without them
        icons_state = icons_hidden(base.capture_desktop(size=None), screen)
        if "hidden" not in icons_state:
            # The toggle is a flip and it did not take on the windows-2022 image.
            # HideIcons is what the shell applies when it starts, so it is started
            # again - here, before any window of the run exists, so nothing the
            # product owns is closed by it - and the frame is read once more.
            restart = restart_shell()
            icons_note += f"; {restart}"
            icons_state = icons_hidden(base.capture_desktop(size=None), screen)
        # The desktop's composition is settled before anything of the product is on
        # screen: the Explorer window goes down first, so that the Notepad the
        # product opens afterwards is the window Windows gives focus to, which is
        # where the typing has to land.
        work_bottom = _work_bottom(screen[1])
        corner = explorer_rect(box, screen, work_bottom, live.pill_width()) if box is not None else None
        explorer_note = "no watermark block was found, so no Explorer window was opened"
        explorer_hwnd = 0
        explorer_title = ""
        if corner is not None:
            explorer_hwnd, explorer_note = open_explorer(Path.home())
            if explorer_hwnd:
                explorer_title = _window_text(_user32(), explorer_hwnd)
                explorer_note = place_window(explorer_hwnd, corner)
                time.sleep(0.5)
        for _ in range(3):
            await harness.frame(frame, changed_rect=[0, 0, harness.size[0], harness.size[1]])
            await asyncio.sleep(0.3)
        write(plan_file, HERO_PLAN)
        live.feed.titled(HERO_UTTERANCE)
        await harness.say(HERO_UTTERANCE)
        # Notepad keeps the size Windows gave it and moves to the upper left. The
        # corner it used to be pushed into belongs to the Explorer window now.
        await pump_with_go(harness, 60.0, lambda _res: bool(getattr(actor, "window", 0)))
        placement = ""
        if getattr(actor, "window", 0) and corner is not None:
            placement = place_notepad(actor.window, screen, corner)
            time.sleep(0.4)  # the window paints in its new place before typing goes in
        await pump_with_go(harness, 120.0, typed)
        live.paint()
        time.sleep(0.05)
        # The Explorer window has to survive the shutter: hide_foreign_windows
        # minimises every window whose title is not in this list, and the window the
        # watermark block was given to was minimised out of the picture it was
        # placed for, which is why the last frame showed wallpaper in that corner
        # while the report said a window was there.
        shot = capture(
            out,
            "shot-05-hero.png",
            keep=(getattr(actor, "title", ""), "Drishti", explorer_title),
        )
        # Read at the shutter: the window the block was given to has to still be on
        # screen and still over it. This, not a colour measurement, is the fact that
        # a window is in front of the watermark.
        over = window_covers(explorer_hwnd, box) if box is not None else {"ok": True, "note": "no block to cover"}
        result = harness.result
        return {
            **shot,
            "states": result.states,
            "queue": [str(t.get("title", "")) for t in result.tasks if str(t.get("state")) == "queued"],
            "plans": [list(item.get("steps") or []) for item in result.plans],
            "lines": [str(command.get("line", "")) for command in result.commands],
            "window": getattr(actor, "title", ""),
            "window_text": actor.read_text() if actor is not None else None,
            "typed": typed(),
            "composition": {
                "notepad": placement,
                "explorer": explorer_note,
                "explorer_rect": corner,
                "pill": "the product's own position: centred, one margin above the taskbar",
            },
            "desktop": {**desktop, "read_back": plain, "colour": desktop_rgb, "icons": icons_note},
            "icons": icons_state,
            "explorer_window": over,
            "watermark": {
                "box": box,
                **watermark_check(baseline, box, out / "shot-05-hero.png", over),
            },
            "stale": stale,
            "notes": list(getattr(actor, "notes", []) or []),
        }
    finally:
        stop_watching.set()
        watcher.join(timeout=5)
        await harness.close()


async def drive(
    url: str,
    plan_file: Path,
    utterances: tuple[str, ...],
    plans: tuple[str, ...],
    target: str,
    out: Path,
    live: Any,
) -> dict[str, Any]:
    from drishti.client.dispatch import desktop_actor
    from drishti.harness import Harness

    actor = desktop_actor(sys.platform)
    live.reset()
    harness = Harness(url, mode="background", platform="windows", actor=actor, target_app=target)
    await harness.open()
    await report_front(harness, target)
    # The pill is painted from this session while it runs: a real step, a real tick.
    stop_watching = threading.Event()
    watcher = threading.Thread(target=live.watch, args=(harness, stop_watching), daemon=True)
    watcher.start()
    try:
        frame = base.capture_desktop()
        for _ in range(3):
            await harness.frame(frame, changed_rect=[0, 0, harness.size[0], harness.size[1]])
            await asyncio.sleep(0.3)
        for index, utterance in enumerate(utterances):
            write(plan_file, plans[index])
            before = len(harness.result.tasks)
            live.feed.titled(utterance)  # the user's own words head the panel
            await harness.say(utterance)
            await pump_with_go(
                harness,
                60.0,
                lambda res, before=before: len(res.tasks) > before and base.settled(res),
            )
        await asyncio.sleep(1.0)
        result = harness.result
        return {
            "refused": sum(
                1
                for item in result.errors
                if "not sent, waiting for approval" in str(item.get("message", ""))
            ),
            "states": result.states,
            "lines": [str(command.get("line", "")) for command in result.commands],
            # The plan the engine really showed for this task, so a tick on its
            # closing `done` step counts as this task's own, not another's.
            "plans": [list(item.get("steps") or []) for item in result.plans],
            "steps": result.steps,
            "errors": list(result.errors),
            "window": getattr(actor, "title", ""),
            "window_text": actor.read_text() if actor is not None else None,
            "notes": list(getattr(actor, "notes", []) or []),
        }
    finally:
        stop_watching.set()
        watcher.join(timeout=5)
        await harness.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="the page's frames from one real Windows run")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--out", default="frames-page")
    args = parser.parse_args(argv)

    if sys.platform != "win32":
        print("this script drives a real Windows desktop; it does nothing anywhere else")
        return 2

    # The frame's coordinates and the windows' coordinates have to be one space, and
    # the pill has to be drawn at the size it lands at. Set before any window opens.
    awareness = make_process_dpi_aware()

    # Evidence only: the pill keeps itself out of every capture path in use, and
    # a frame that is meant to show the product's own interface has to be the
    # one exception. Nothing else sets this.
    os.environ["DRISHTI_PILL_CAPTURABLE"] = "1"
    # The plan on the pill has to be a plan the engine really showed and the
    # client really answered, so the preview is on for this run and pump_with_go
    # answers it. A pill whose steps were drawn in would not be a capture.
    os.environ["DRISHTI_PLAN_PREVIEW"] = "1"
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report: list[str] = []
    shots: list[dict[str, Any]] = []
    plan_file = write(out / "plan.txt", OPEN_PLAN)
    from io import BytesIO

    from PIL import Image

    from drishti.pill.theme import PillTheme

    theme = PillTheme()
    screen = base.capture_desktop(size=None)
    screen_width, screen_height = Image.open(BytesIO(screen)).size
    plan_height = theme.plan_height(len(plan_module_steps(HERO_PLAN)), queued=2)
    scale_line = display_scale(theme.px_width)
    report.append(scale_line)
    report.append(f"process dpi awareness: set to {awareness}")
    report.append(
        f"desktop: {screen_width}x{screen_height}; the pill is {theme.px_width}px wide at 100% scale "
        f"({100 * theme.px_width / screen_width:.1f}% of the frame's width), "
        f"{plan_height}px tall in the plan with a queue "
        f"({100 * plan_height / screen_height:.1f}% of its height)"
    )
    brain, brain_log = base.start_brain(args.port, out / "brain.log", plan_file)
    live = LivePill()
    ok = True
    try:
        address = base.wait_for_port(args.port, brain)
        if address is None:
            print("FAIL: the brain never accepted a connection")
            return 1
        url = base.brain_url(out / "brain.log", address, args.port)

        typed = asyncio.run(
            drive(
                url,
                plan_file,
                ("open Notepad", "type release notes, first draft"),
                (OPEN_PLAN, TYPE_PLAN),
                "Notepad",
                out,
                live,
            )
        )
        report.append(f"typing: {typed}")
        report.append(f"plan refusals in the typing scenario: {typed.get('refused', 0)}")
        shots.append(
            {
                **capture(out, "shot-01-notepad-typing.png", keep=(typed["window"], "Drishti")),
                "ran": "open Notepad, type a real line",
                "window": typed["window"],
            }
        )
        typed_shot = shots[-1]
        if not typed["window"] or "release notes" not in str(typed.get("window_text") or ""):
            typed_shot["why"] = (
                f"Notepad does not hold the typed line: window={typed['window']!r} text={typed.get('window_text')!r}"
            )
        stray = ticks_from_another_task(typed, live.feed)
        if stray:
            typed_shot["why"] = f"the pill is showing another task's ticks: {stray}"

        # The hero is the frame the page leads with: four lines the product typed,
        # the plan it showed before acting, and two instructions still waiting
        # behind that task. All three are the product's own state.
        hero_run = asyncio.run(hero(url, plan_file, out, live))
        report.append(f"hero: {hero_run}")
        hero_shot = dict(hero_run)
        plan_steps = hero_run["plans"][0] if hero_run["plans"] else []
        hero_shot.update(
            {
                "ran": f"one instruction, split into {len(hero_run['states'])} tasks: {HERO_UTTERANCE!r}",
                "window": hero_run["window"],
                "pill": (
                    f"the engine's own plan ({len(plan_steps)} steps, {theme.max_steps} shown and "
                    f'"+{max(0, len(plan_steps) - theme.max_steps)} more" when longer), '
                    f"running {live.feed.running_step()!r}, ticked {len(live.feed.ticked())}, "
                    f"queued behind it {hero_run['queue']}"
                ),
            }
        )
        problems = hero_problems(hero_run, live.feed)
        if problems:
            hero_shot["why"] = "; ".join(problems)
        shots.append(hero_shot)

        searched = asyncio.run(drive(url, plan_file, (f"open chrome {SEARCH_URL}",), (SEARCH_PLAN,), "chrome", out, live))
        # The actor looks for the window once, three seconds in, and a browser can
        # appear after that. Find it the way Windows names it before the shutter,
        # or the frame is of whatever happened to be on the desktop.
        if not searched["window"]:
            late = browser_window()
            if late:
                searched["window"] = late
                searched["notes"].append(f"window found by class after the drive: {late!r}")
        report.append(f"searching: {searched}")
        search_shot = capture(out, "shot-03-search.png", keep=(searched["window"], "Drishti"))
        search_shot.update(
            {
                "ran": f"open chrome {SEARCH_URL}",
                "window": searched["window"],
                "pill": f"running step from the task's own line: {live.feed.running_step()!r}; ticked: {live.feed.ticked()}",
            }
        )
        # A frame of the wrong desktop is worse than no frame: the browser drive
        # must have opened a real window, or this picture is not the page. What the
        # engine's own task state ended on is reported beside the frame rather than
        # gating the run: the picture claims a real browser window the product
        # opened, and it can neither support nor refute whether the task's last
        # state was "done" - a run that is red on every dispatch hides the next
        # real failure inside its noise.
        stray = ticks_from_another_task(searched, live.feed)
        if stray:
            search_shot["why"] = f"the pill is showing another task's ticks: {stray}"
        elif not searched["window"]:
            search_shot["why"] = (
                f"the browser drive opened no window: {searched['states']} {searched['notes']}"
            )
        search_shot["real"] = (
            f"window {searched['window']!r}; the task's own last states were {searched['states']}"
        )
        shots.append(search_shot)

        failed = asyncio.run(drive(url, plan_file, ("open nosuchapp.exe",), (FAIL_PLAN,), "Notepad", out, live))
        report.append(f"failure: {failed}")
        # The pill's error state, with the reason the run actually failed.
        reason = " ".join(str(item.get("message", "")) for item in failed["errors"]).strip()
        live.feed.failed(reason or "the run failed")
        live.paint()
        time.sleep(0.5)
        error_shot = capture(out, "shot-04-pill-error.png", keep=(failed["window"], "Drishti"))
        error_shot.update(
            {
                "ran": "open nosuchapp.exe, which is not on this machine: the failure is real, and the pill shows that failure's own words",
                "window": failed["window"],
            }
        )
        if not failed["errors"]:
            error_shot["why"] = "the run did not fail, so there is no error state to show"
        shots.append(error_shot)

        # The panel at rest: the header, the row you speak through and the mode
        # row, with no task on it. This is the state a person sees most, and it is
        # the product's own model painted by the product's own renderer into the
        # real window - but nothing ran for it, and the frame says exactly that.
        live.rest()
        time.sleep(0.4)
        rest_shot = {
            **capture(out, "shot-07-pill-panel.png", keep=("Drishti",)),
            "ran": "nothing: this frame is the panel at rest, not a task",
            "pill": (
                "the resting panel, painted by the product's renderer in its own window: "
                f"mode {base.SESSION_MODE!r}, no task, no steps"
            ),
            "real": "the window is real and the pixels are the desktop; no task ran for this frame",
        }
        if live.window is None:
            rest_shot["why"] = "the pill window could not be opened, so the panel is not in the frame"
        shots.append(rest_shot)
    finally:
        live.close()

    stop(brain, brain_log)
    shots.append(element_tree_console(out))

    # No shot-02: it was the same desktop as the hero, and two names for one
    # picture is how a page ends up claiming four states it does not have.

    # No listening frame: its waveform would have to be drawn, because a runner
    # has no microphone. A drawn waveform on a page that shows real captures is
    # the one thing this run must not produce, so it is not produced at all. That
    # frame is recorded on a real laptop with a real microphone, or not shown.

    lines = ["# page frames", ""]
    for shot in shots:
        lines.append(f"- {shot.get('file')}: {shot.get('bytes', 0)} bytes, saved={shot.get('saved')}")
        for key in ("ran", "window", "pill", "real", "why", "exit"):
            if shot.get(key):
                lines.append(f"    {key}: {shot[key]}")
    lines.append("")
    lines.extend(report)
    (out / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    missing = [shot["file"] for shot in shots if not shot.get("saved")]
    if missing:
        print(f"FAIL: frames that came out blank and must not be shipped: {missing}")
        ok = False
    why = [f"{shot['file']}: {shot['why']}" for shot in shots if shot.get("why")]
    if why:
        print("FAIL: frames that are not the picture they claim to be:")
        for line in why:
            print(f"  {line}")
        ok = False
    # Two names for one picture is how a page claims four states and shows one.
    hashes = {
        shot["file"]: hashlib.sha256((out / shot["file"]).read_bytes()).hexdigest()
        for shot in shots
        if (out / shot["file"]).exists()
    }
    seen: dict[str, str] = {}
    for name, digest in hashes.items():
        if digest in seen:
            print(f"FAIL: {name} is the same picture as {seen[digest]}")
            ok = False
        else:
            seen[digest] = name
    if "scaled by Windows" in scale_line:
        print(f"FAIL: the pill was stretched by the display scale instead of drawn at it: {scale_line}")
        ok = False
    if live.window is None:
        print(f"FAIL: the pill never opened on this machine: {live.notes}")
        ok = False
    elif live.notes:
        print(f"FAIL: the pill could not paint: {live.notes}")
        ok = False
        ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
