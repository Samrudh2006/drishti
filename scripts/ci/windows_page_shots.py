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
        self.window = open_pill()
        self.notes: list[str] = []
        if self.window is None:
            self.notes.append("the pill window could not be opened on this machine")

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


def outside_text(titles: tuple[str, ...] = ("Notepad",)) -> tuple[str | None, str]:
    """A window's edit text as a second tool reads it, or None and why it could not.

    pywinauto has no stake in our code: the actor reads the window back through our
    own ctypes calls, and this reads it through a different library. When the two
    disagree the frame is wrong, and that disagreement is worth more than either
    reading on its own.

    The routes are tried in order and the longest answer wins, because the obvious
    one is a trap: on the modern Notepad the edit control's own text is the words
    "Text Editor" - its accessible name - while the document's text is what was
    typed. Every route is recorded in the reason, so a frame that fails says which
    answers the outside tool got rather than only that it disagreed.
    """
    try:
        from pywinauto import Desktop
    except Exception as exc:  # a box without the extra: say so, do not guess
        return None, f"pywinauto is not installed here: {type(exc).__name__}: {exc}"
    seen: list[str] = []
    best: tuple[str, str] = ("", "")
    for backend in ("uia", "win32"):
        try:
            desktop = Desktop(backend=backend)
            for title in titles:
                matches = desktop.windows(title_re=f".*{title}.*")
                if not matches:
                    seen.append(f"{backend}: no window matching {title!r}")
                    continue
                window = matches[0]
                candidates: list[tuple[str, str]] = []
                if backend == "uia":
                    for ctype in ("Document", "Edit"):
                        try:
                            elements = window.descendants(control_type=ctype)
                        except Exception:
                            continue
                        for element in elements:
                            for how, getter in (
                                (f"uia {ctype} get_value", lambda e=element: str(e.get_value() or "")),
                                (f"uia {ctype} text", lambda e=element: e.window_text() or ""),
                            ):
                                try:
                                    candidates.append((how, getter()))
                                except Exception:
                                    pass
                else:
                    try:
                        candidates.append((
                            "win32 Edit text",
                            window.child_window(class_name="Edit").window_text() or "",
                        ))
                    except Exception:
                        pass
                for how, text in candidates:
                    if not text:
                        continue
                    seen.append(f"{how}={text!r}")
                    if len(text) > len(best[0]):
                        best = (text, how)
        except Exception as exc:
            seen.append(f"{backend}: {type(exc).__name__}: {exc}")
    if best[0]:
        return best[0], f"pywinauto {best[1]}"
    return None, "; ".join(seen) or "no backend could read it"


def outside_pill() -> tuple[bool, str]:
    """Whether a window of the pill's own class exists, and where it is.

    Only the window is checked. The pill paints itself and exposes no automation
    providers, so nothing inside it is visible to this or any other outside tool -
    that limit is written down in docs/PAGE-FRAMES.md rather than worked around.
    """
    try:
        from pywinauto import Desktop
    except Exception as exc:
        return False, f"pywinauto is not installed here: {type(exc).__name__}: {exc}"
    try:
        window = Desktop(backend="win32").window(class_name="DrishtiPillWindow")
        if not window.exists(timeout=2):
            return False, "no window of class DrishtiPillWindow"
        rect = window.rectangle()
        return True, f"DrishtiPillWindow at ({rect.left},{rect.top}) {rect.width()}x{rect.height()}"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


def ticks_from_another_task(result: dict[str, Any], feed: Any) -> list[str]:
    """Ticks on the pill that this scenario never sent.

    Each frame's pill must show that frame's own task: its own lines and the plan
    the engine showed for it. A tick from anywhere else means the feed was carried
    over from the scenario before, and a frame like that claims work the product
    did not do in it.
    """
    own = {str(line) for line in result.get("lines") or []}
    for plan in result.get("plans") or []:
        own |= {str(step) for step in plan}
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
        # The shell reads that value at start; the toggle is what takes effect now.
        if int(was) != 1:
            progman = user32.FindWindowW("Progman", None)
            user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
            user32.SendMessageW(progman, 0x0111, 0x7402, 0)  # WM_COMMAND, toggle desktop icons
        notes["icons"] = f"HideIcons was {int(was)}, now 1; shell toggled"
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


def cover_rect(box: tuple[int, int, int, int], screen: tuple[int, int], work_bottom: int) -> tuple[int, int, int, int]:
    """A window rectangle that covers the watermark block and still shows desktop.

    It reaches the right edge and the bottom of the work area - the corner the
    watermark sits in - and stops short of the top and left, so the frame still
    shows a desktop with a window on it rather than a maximised screen.
    """
    width, height = screen
    left = min(int(width * 0.22), max(0, box[0] - 40))
    top = min(int(height * 0.12), max(0, box[1] - 40))
    # Down to the bottom of the screen, not the work area: the watermark block runs
    # past the taskbar's top edge, and a window that stopped there left 32px of it
    # showing. The part behind the taskbar is behind the taskbar, which is fine.
    return (left, top, width, max(work_bottom, height))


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


def watermark_gone(
    baseline: bytes, box: tuple[int, int, int, int] | None, path: Path | None = None
) -> str:
    """Read the saved frame back and say whether the watermark's block is covered.

    The check is not "the picture looks clean". It is the block that held the
    watermark text, re-read from the file that was saved, compared pixel for pixel
    with the same block in the baseline frame taken before any window was opened.
    A window in front of it replaces every one of those pixels; anything left
    unchanged is a corner of the watermark still showing, including at the edge.
    """
    from io import BytesIO

    from PIL import Image

    if box is None:
        return "no watermark text was found in the baseline frame, so there was nothing to cover"
    target = path or Path("shot-05-hero.png")
    if not target.exists():
        return f"the frame was not saved at {target}, so the block could not be re-read"
    before = list(Image.open(BytesIO(baseline)).convert("RGB").crop(box).getdata())
    after = list(Image.open(target).convert("RGB").crop(box).getdata())
    if len(before) != len(after):
        return f"the frame is not the size of the baseline: {len(after)} pixels against {len(before)}"
    changed = sum(1 for a, b in zip(before, after, strict=True) if a != b)
    share = 100.0 * changed / max(1, len(before))
    verdict = "clean" if share >= 99.0 else "watermark block still partly visible"
    return f"block {box} re-read from {target.name}: {changed} of {len(before)} pixels changed ({share:.1f}%), {verdict}"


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
        while approved < len(harness.result.plans):
            await harness.approve_plan()
            approved += 1
        if stop_when is not None and stop_when(harness.result):
            break
    return harness.result


async def hero(url: str, plan_file: Path, out: Path, live: Any) -> dict[str, Any]:
    """The frame on the page: four real typed lines, the real plan, the real queue.

    The shutter is not a sleep: it fires on the moment the last typed line is in
    Notepad, the one moment the frame can show all three things at once - text on
    the screen, a plan on the pill, and instructions still waiting behind it. It is
    taken here, with the harness still open, because the queue is only in the pill
    for as long as the first task is the running one.
    """
    from drishti.actor import actor_for_platform
    from drishti.harness import Harness

    actor = actor_for_platform(sys.platform)
    live.reset()
    harness = Harness(url, mode="background", platform="windows", actor=actor, target_app="Notepad")
    await harness.open()
    stop_watching = threading.Event()
    watcher = threading.Thread(target=live.watch, args=(harness, stop_watching), daemon=True)
    watcher.start()

    def typed(_result: Any = None) -> bool:
        text = actor.read_text() if actor is not None else None
        return bool(text) and HERO_LINES[-1] in str(text)

    try:
        frame = base.capture_desktop()
        # Before anything opens: where the runner's desktop watermark is, measured
        # on this desktop rather than assumed.
        baseline = base.capture_desktop(size=None)
        box = watermark_box(baseline)
        desktop = neutral_desktop(out)
        time.sleep(1.5)  # the shell repaints the wallpaper and the icons away
        plain = desktop_is_plain(base.capture_desktop(size=None))
        for _ in range(3):
            await harness.frame(frame, changed_rect=[0, 0, harness.size[0], harness.size[1]])
            await asyncio.sleep(0.3)
        write(plan_file, HERO_PLAN)
        await harness.say(HERO_UTTERANCE)
        # As soon as Notepad has a window, put it in front of the watermark corner
        # and let the rest of the plan type into it there.
        await pump_with_go(harness, 60.0, lambda _res: bool(getattr(actor, "window", 0)))
        placement = ""
        if box is not None and getattr(actor, "window", 0):
            screen = _desktop_size()
            work_bottom = _work_bottom(screen[1])
            rect = cover_rect(box, screen, work_bottom)
            placement = place_window(actor.window, rect)
            time.sleep(0.4)  # the window paints in its new place before typing goes in
        await pump_with_go(harness, 120.0, typed)
        live.paint()
        time.sleep(0.05)
        shot = capture(out, "shot-05-hero.png", keep=(getattr(actor, "title", ""), "Drishti"))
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
            "desktop": {**desktop, "read_back": plain},
            "watermark": {
                "box": box,
                "placement": placement,
                "check": watermark_gone(baseline, box, out / "shot-05-hero.png"),
            },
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
    from drishti.actor import actor_for_platform
    from drishti.harness import Harness

    actor = actor_for_platform(sys.platform)
    live.reset()
    harness = Harness(url, mode="background", platform="windows", actor=actor, target_app=target)
    await harness.open()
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
            await harness.say(utterance)
            await pump_with_go(
                harness,
                60.0,
                lambda res, before=before: len(res.tasks) > before and base.settled(res),
            )
        await asyncio.sleep(1.0)
        result = harness.result
        return {
            "states": result.states,
            "lines": [str(command.get("line", "")) for command in result.commands],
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
    report.append(display_scale(theme.px_width))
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
        outside, how = outside_text()
        typed_shot["outside"] = f"{how}: {outside!r}" if outside is not None else how
        if outside is not None and str(typed.get("window_text") or "").strip() not in ("", outside.strip()):
            typed_shot["why"] = (
                f"the outside tool reads {outside!r}, we reported {typed.get('window_text')!r}"
            )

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
        stray = ticks_from_another_task(hero_run, live.feed)
        pill_seen, pill_where = outside_pill()
        hero_shot["outside_pill"] = pill_where
        outside, how = outside_text()
        hero_shot["outside"] = f"{how}: {outside!r}" if outside is not None else how
        if stray:
            hero_shot["why"] = f"the pill is showing another task's ticks: {stray}"
        elif live.window is not None and not pill_seen:
            hero_shot["why"] = f"the outside tool cannot see the pill's window: {pill_where}"
        elif outside is not None and outside.strip() != str(hero_run.get("window_text") or "").strip():
            hero_shot["why"] = (
                f"the outside tool reads {outside!r}, we reported {hero_run.get('window_text')!r}"
            )
        elif not hero_run["typed"]:
            hero_shot["why"] = f"the four typed lines are not all in Notepad: {hero_run['window_text']!r}"
        elif not hero_run["plans"]:
            hero_shot["why"] = "the engine showed no plan, so the pill has none to show"
        elif len(hero_run["queue"]) < 2:
            hero_shot["why"] = f"nothing was queued behind the task: {hero_run['states']}"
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
        # must have opened a window and finished, or this picture is not the page.
        stray = ticks_from_another_task(searched, live.feed)
        if stray:
            search_shot["why"] = f"the pill is showing another task's ticks: {stray}"
        elif not searched["window"] or "done" not in [state for _, state in searched["states"]]:
            search_shot["why"] = (
                f"the browser drive opened no window or did not finish: {searched['states']} {searched['notes']}"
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
        for key in ("ran", "window", "pill", "outside", "outside_pill", "real", "why", "exit"):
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
