"""A harness client that carries out the commands it is sent, on Windows.

The harness answers every command with an acknowledgement, which proves the
protocol and nothing about the desktop. This actor is what makes a harness run
end-to-end: it opens the app, puts the caret in it, types the text, and reports
what it did. The frame captured afterwards is then a genuine picture of this
software driving a real machine.

Three rules this module keeps:

- a key event that Windows refused is a failure, not a success: SendInput's
  return value is checked, and the ack carries the refusal;
- an app that is already open is focused rather than opened twice, so a plan
  that runs once per task does not leave two windows on the desktop;
- anything outside the five verbs is refused rather than pretended.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes
from typing import Any

from drishti import opening, readback
from drishti._win32 import OUR_TAG

__all__ = ["DesktopActor", "INPUT", "Unsupported"]

SUPPORTED = ("open", "type", "press", "move", "click")

# The named keys a plan can press, as Windows virtual-key codes. A key, not a
# character: Enter is VK_RETURN, and a unicode event for U+000A is not the same
# thing - an edit control takes the first as a line break and ignores the second.
# Only single keys: a chord is refused rather than half-pressed.
PRESS_KEYS = {
    "return": 0x0D,
    "tab": 0x09,
    "escape": 0x1B,
    "space": 0x20,
    "backspace": 0x08,
    "delete": 0x2E,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
}
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_KEYUP = 0x0002
SW_RESTORE = 9
INPUT_KEYBOARD = 1
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004

# The INPUT union, in the sizes Windows checks. SendInput rejects the whole call
# when cbSize is not exactly sizeof(INPUT), which is 40 bytes on a 64-bit build:
# a struct without the union is 32, and then every keystroke is silently dropped.
# Fixed widths, not ctypes.wintypes: LONG there is c_long, which is 8 bytes on a
# 64-bit Linux build, so the same struct would be a different size on the box
# that tests it and the box that runs it.
ULONG_PTR = ctypes.c_size_t
LONG = ctypes.c_int32
DWORD = ctypes.c_uint32
WORD = ctypes.c_uint16


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", LONG),
        ("dy", LONG),
        ("mouseData", DWORD),
        ("dwFlags", DWORD),
        ("time", DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", WORD),
        ("wScan", WORD),
        ("dwFlags", DWORD),
        ("time", DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", DWORD), ("wParamL", WORD), ("wParamH", WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", DWORD), ("u", _INPUTUNION)]


def key_record(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
    """One keyboard record, marked as this program's.

    The mark is what lets the client's keyboard hook tell the agent's keys from the
    person's. Without it the hook has only Windows' own "injected" flag, which every
    macro tool, every on-screen keyboard and every Remote Desktop session sets too, so
    it cannot both ignore the agent and keep working for the person.
    """
    return INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(ki=KEYBDINPUT(vk, scan, flags, 0, OUR_TAG)))


class Unsupported(RuntimeError):
    """The command is one this actor will not carry out."""


class WindowsRefused(RuntimeError):
    """Windows refused an input call. A refusal is reported, never swallowed."""


EXECUTABLES = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "paint": "mspaint.exe",
    "chrome": "chrome.exe",
    "edge": "msedge.exe",
}

# How long a launched app gets to put a window on the screen. A notepad has one in a
# few hundred milliseconds; a browser on a fresh profile has to start, create that
# profile and paint, which is slower than an editor and was not what three seconds
# allowed. The searching run on the runner reported "no window was opened" on every
# attempt, and the window was still coming.
WINDOW_WAIT_S = 3.0
BROWSER_WINDOW_WAIT_S = 10.0
BROWSERS = ("chrome.exe", "msedge.exe")


# Where a browser lives when it is installed but not on PATH, which is the normal
# case on a fresh Windows machine: the runner has Edge and cannot find it by name.
BROWSER_PATHS = {
    "msedge.exe": (
        r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
        r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
        r"%LocalAppData%\Microsoft\Edge\Application\msedge.exe",
    ),
    "chrome.exe": (
        r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
        r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
        r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
    ),
}


def resolve_executable(exe: str) -> str:
    """The real path of an installed browser, or the name it was given.

    A browser that is installed but not on PATH cannot be started by its bare
    name, and a fallback that is also a bare name fails the same way. This looks
    where Windows actually installs them.
    """
    for candidate in BROWSER_PATHS.get(exe.lower(), ()):
        expanded = os.path.expandvars(candidate)
        if os.path.isfile(expanded):
            return expanded
    return exe


class DesktopActor:
    """Carries out `open`, `type`, `press`, `move` and `click` on a real desktop."""

    def __init__(self, platform: str | None = None) -> None:
        if (platform or sys.platform) != "win32":
            raise RuntimeError("the desktop actor drives a real Windows desktop; this is not one")
        self.window: int = 0  # the window this actor opened or focused
        self.title: str = ""
        self.exe: str = ""  # the app it launched, for a window that shows up later
        self.notes: list[str] = []  # what happened, in order, for the report
        self.candidates: tuple[str, ...] = ()  # window images to look for
        self._make_dpi_aware()

    # -- the verbs ----------------------------------------------------------

    def run(self, cmd: dict[str, Any]) -> dict[str, Any]:
        """Carry out one command. Returns what was done, for the acknowledgement."""
        line = str(cmd.get("line", ""))
        verb, _, rest = line.partition(" ")
        verb = verb.strip()
        if verb not in SUPPORTED:
            raise Unsupported(f"the harness actor does not carry out {verb!r}")
        if verb == "open":
            target = rest.strip().strip('"')
            self._open(target)
            return {"via": "harness-actor", "did": f"open {target}", "window": self.title, "notes": self.notes}
        if verb == "type":
            text = rest.strip().strip('"')
            preserve_focus = cmd.get("preserve_focus") is True
            typed = self._type(text, preserve_focus=True) if preserve_focus else self._type(text)
            # A confirmed write does not re-focus the actor's previous window just
            # to read it. The approved control may be in a different window.
            shown = None if preserve_focus else self._read_back(text)
            # The window is the proof. A run that typed into nothing must say so
            # here, not leave an empty box for someone to notice in a picture. The
            # sentence carries both counts, because the two numbers are the whole
            # diagnosis: 78 sent and 74 shown is a race, 78 sent and 0 shown is a
            # window that took nothing.
            if shown is not None and text not in shown:
                raise WindowsRefused(
                    f"typed {typed} chars but the window shows {len(shown)} "
                    f"({shown[:60]!r}) after waiting {readback.DEADLINE_S:.1f}s for the rest"
                )
            return {
                "via": "harness-actor",
                "did": f"typed {typed} chars into {self.title or 'the screen'}",
                **({"text": shown[:200]} if shown is not None else {}),
            }
        if verb == "press":
            key = rest.strip().lower()
            if key not in PRESS_KEYS:
                raise Unsupported(f"the harness actor presses single keys, not {key!r}")
            self._press(key)
            return {"via": "harness-actor", "did": f"pressed {key}"}
        numbers = [int(part) for part in rest.split() if part.lstrip("-").isdigit()]
        if len(numbers) < 2:
            raise Unsupported(f"{verb} needs a point: {line!r}")
        self._point(numbers[0], numbers[1])
        if verb == "click":
            self._click()
        return {"via": "harness-actor", "did": f"{verb} {numbers[0]} {numbers[1]}"}

    # -- the OS calls -------------------------------------------------------

    def _make_dpi_aware(self) -> None:  # pragma: no cover - calls SendInput/user32, needs a Windows desktop

        """Physical pixels, so a window rectangle and a screenshot agree.

        A DPI-unaware process is given scaled coordinates, and then a crop of a
        window lands a little off in every direction.
        """
        try:
            self._user32().SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
            return
        except Exception:
            pass
        try:
            ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)  # type: ignore[attr-defined]
        except Exception:
            pass

    def _user32(self) -> Any:  # pragma: no cover - calls SendInput/user32, needs a Windows desktop

        return ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]

    def _kernel32(self) -> Any:  # pragma: no cover - calls SendInput/user32, needs a Windows desktop

        return ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]

    def _open(self, target: str) -> None:
        """Start an app by name, or focus the window it already has.

        What the opener resolved arrives concrete: a page, a settings page, a
        folder or a program's own path. The shell opens the first three and there
        is no window of ours to wait for; a program path goes through the launch
        below so its window can be found, focused and captured.
        """
        if opening.is_uri(target) or os.path.isdir(target):
            opening.open_uri(target)
            self.notes.append(f"opened {target}")
            return
        if os.path.isfile(target):
            name, argument = target, ""
        else:
            name, _, argument = target.partition(" ")
        name = name.strip()
        exe = resolve_executable(EXECUTABLES.get(name.lower(), name))
        argv = [exe]
        if os.path.basename(exe).lower() in ("chrome.exe", "msedge.exe"):
            # A first-run bubble or a "restore pages" prompt would sit in front of
            # the page the frame is meant to show.
            argv += ["--no-first-run", "--no-default-browser-check"]
        if argument.strip():
            argv.append(argument.strip())
        self.candidates = (exe.lower(),)
        existing = self._window_of(exe)
        if existing:
            self.window = existing
            self.title = self._title(existing)
            self._focus(existing)
            return
        try:
            subprocess.Popen(argv, close_fds=True)  # noqa: S603 - a fixed name or the plan's own text
            self.notes.append(f"launched {' '.join(argv)}")
        except FileNotFoundError:
            # Chrome is not on PATH on a fresh runner; Edge is. A URL opens in
            # whichever browser the machine actually has.
            fallback = resolve_executable("msedge.exe") if argument.strip() else ""
            if not fallback or fallback.lower() == "msedge.exe":
                raise WindowsRefused(
                    f"{exe} is not on this machine, and no Edge was found where Windows installs it"
                ) from None
            self.notes.append(f"{exe} is not on this machine, trying {fallback}")
            subprocess.Popen([fallback, argument.strip()], close_fds=True)  # noqa: S603
            exe = fallback
            self.candidates = (fallback.lower(),)
        self.exe = exe
        # Acknowledge when the app is launched, not when its window appears: a
        # browser can take longer to paint than a client waits for an ack, and a
        # slow launch is not a failure. The window is found when it is needed.
        wait = self.window_wait(exe)
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            time.sleep(0.25)
            if self._resolve_window():
                self.notes.append(f"window appeared: {self.title!r}")
                self._focus(self.window)
                time.sleep(0.3)  # let the window paint before the next frame
                return
        self.notes.append(f"no window yet after {wait:.0f}s; it is looked for again before the crop")

    def _type(self, text: str, *, preserve_focus: bool = False) -> int:  # pragma: no cover - calls SendInput/user32, needs a Windows desktop

        """Type text as unicode key events, then check Windows took every one."""
        if self.window and not preserve_focus:
            self._focus(self.window)
            self._click_inside(self.window)
        records = []
        for char in text:
            records.append(key_record(scan=ord(char), flags=KEYEVENTF_UNICODE))
            records.append(key_record(scan=ord(char), flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
        array = (INPUT * len(records))(*records)
        sent = self._user32().SendInput(len(records), array, ctypes.sizeof(INPUT))
        if sent != len(records):
            error = ctypes.get_last_error() if hasattr(ctypes, "get_last_error") else "unknown"
            raise WindowsRefused(f"Windows took {sent} of {len(records)} key events (error {error})")
        # Windows applies the keys on the edit control's own thread, after SendInput
        # returns. The ordinary path reads the field back in `run()`, which already
        # polls. A confirmed write does not read the field back at all, so it waits
        # here. Both were a flat 0.3 s until this change; both now stop as soon as
        # the field holds the line, and 0.3 s stays the longest either will wait.
        if preserve_focus:
            self._wait_until_shown(text)
        return len(text)

    def _press(self, key: str) -> None:  # pragma: no cover - calls SendInput/user32, needs a Windows desktop

        """Press and release one named key, and check Windows took both events."""
        vk = PRESS_KEYS[key]
        records = [key_record(vk=vk), key_record(vk=vk, flags=KEYEVENTF_KEYUP)]
        array = (INPUT * len(records))(*records)
        sent = self._user32().SendInput(len(records), array, ctypes.sizeof(INPUT))
        if sent != len(records):
            error = ctypes.get_last_error() if hasattr(ctypes, "get_last_error") else "unknown"
            raise WindowsRefused(f"Windows took {sent} of {len(records)} key events for {key!r} (error {error})")
        time.sleep(0.05)  # the control applies the key before the next frame

    def _point(self, x: int, y: int) -> None:  # pragma: no cover - calls SendInput/user32, needs a Windows desktop

        if not self._user32().SetCursorPos(int(x), int(y)):
            raise WindowsRefused(f"could not move the pointer to {x},{y}")

    def _click(self) -> None:  # pragma: no cover - calls SendInput/user32, needs a Windows desktop

        user32 = self._user32()
        user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)

    def _click_inside(self, hwnd: int) -> None:  # pragma: no cover - calls SendInput/user32, needs a Windows desktop

        """Put the caret in the window before typing, whatever had focus before."""
        rect = self.window_rect()
        if rect is None:
            return
        left, top, right, bottom = rect
        self._point((left + right) // 2, (top + bottom) // 2)
        self._click()
        time.sleep(0.1)

    # -- window lookups -----------------------------------------------------

    def window_wait(self, exe: str) -> float:
        """How long this app gets to show its window.

        The name is taken from either kind of path separator: this is decided from
        a full Windows path, and the answer must not depend on which OS reads it.
        """
        name = exe.replace("\\", "/").rsplit("/", 1)[-1].lower()
        return BROWSER_WINDOW_WAIT_S if name in BROWSERS else WINDOW_WAIT_S

    def refresh_window(self) -> bool:
        """Look for the window again, for a caller asking later than the launch.

        The launch does not block on the window, so whoever reports on the run has
        to ask again before saying there was none: a window that appeared after the
        launch gave up is a window.
        """
        return self._resolve_window()

    def _resolve_window(self) -> bool:
        """Find this actor's window, and read its title again if it is known.

        The title is not a property of the handle: a browser's window exists before the
        page loads, so a title read at launch stays "Untitled" for the whole run unless
        it is read again. That is what made the searching scenario fail on a page that
        had loaded - the window it listed carried "Example Domain" while the title the
        run reported was "Untitled - Google Chrome".
        """
        if self.window:
            self.title = self._title(self.window)
            return True
        if not self.exe:
            return False
        found = 0
        for image in self.candidates or (self.exe,):
            found = self._window_of(image)
            if found:
                break
        if not found:
            return False
        self.window = found
        self.title = self._title(found)
        return True

    def _title(self, hwnd: int) -> str:
        length = self._user32().GetWindowTextLengthW(hwnd)
        buffer = ctypes.create_unicode_buffer(length + 1)
        self._user32().GetWindowTextW(hwnd, buffer, length + 1)
        return buffer.value

    def _window_of(self, exe: str) -> int:
        """The visible top-level window whose process is running `exe`, if any."""
        user32 = self._user32()
        kernel32 = self._kernel32()
        found: list[int] = []
        target = exe.lower()

        winfunctype = ctypes.WINFUNCTYPE  # type: ignore[attr-defined]  # Windows only
        callback = winfunctype(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def visit(hwnd: int, _param: int) -> bool:
            if not user32.IsWindowVisible(hwnd) or not user32.GetWindowTextLengthW(hwnd):
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            handle = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return True
            try:
                size = wintypes.DWORD(1024)
                path = ctypes.create_unicode_buffer(1024)
                if kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
                    if path.value.lower().endswith(target):
                        found.append(hwnd)
            finally:
                kernel32.CloseHandle(handle)
            return True

        user32.EnumWindows(callback(visit), 0)
        return found[0] if found else 0

    def windows_of(self, exe: str) -> list[dict[str, object]]:
        """Every visible top-level window the process `exe` owns, with what names it.

        `_window_of` returns the first window that has any text, which is enough to act
        on and not enough to explain a run. When the window we watched showed nothing,
        the question is whether another window existed that we did not watch - a
        first-run or profile window beside the page - and this is what answers it.
        Windows with no title are listed too: an empty window is a fact about the run.
        """
        user32 = self._user32()
        kernel32 = self._kernel32()
        found: list[dict[str, object]] = []
        target = exe.lower()

        winfunctype = ctypes.WINFUNCTYPE  # type: ignore[attr-defined]  # Windows only
        callback = winfunctype(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def visit(hwnd: int, _param: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            handle = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return True
            try:
                size = wintypes.DWORD(1024)
                path = ctypes.create_unicode_buffer(1024)
                if not kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
                    return True
                if not path.value.lower().endswith(target):
                    return True
                klass = ctypes.create_unicode_buffer(256)
                user32.GetClassNameW(hwnd, klass, 256)
                found.append(
                    {
                        "title": self._title(hwnd),
                        "class": klass.value,
                        "pid": int(pid.value),
                        "exe": path.value,
                    }
                )
            finally:
                kernel32.CloseHandle(handle)
            return True

        user32.EnumWindows(callback(visit), 0)
        return found

    def _focus(self, hwnd: int) -> None:
        user32 = self._user32()
        user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
        user32.BringWindowToTop(hwnd)
        self._wait_foreground(hwnd)

    def _wait_foreground(self, hwnd: int, seconds: float = 0.2) -> None:  # pragma: no cover

        """Wait until Windows says this window is in front, or until `seconds` pass.

        The 0.2 s this replaces was a flat sleep after every focus. A window that is
        already in front - the ordinary case, and the one every typed line pays for -
        should not cost 200 ms, and a window that is not yet in front should not be
        typed into. Windows' own answer is the condition, so the wait ends when the
        fact is true rather than when a timer expires. The bound is the old sleep, so
        the slow case is no worse than it was.
        """
        user32 = self._user32()
        deadline = time.monotonic() + seconds
        while True:
            try:
                front = int(user32.GetForegroundWindow() or 0)
            except Exception:
                front = 0
            if front == int(hwnd):
                return
            if time.monotonic() >= deadline:
                return
            time.sleep(0.005)

    def _wait_until_shown(self, text: str, seconds: float = 0.3) -> None:  # pragma: no cover

        """Wait until the window holds `text`, or until `seconds` pass.

        The 0.3 s this replaces was a flat sleep after every typed line. On an idle
        machine the edit control already holds the line when SendInput returns; on a
        loaded one it may not. Polling gives the fast case its time back and keeps the
        old bound for the slow one, so nothing that used to pass can now be read early.
        """
        deadline = time.monotonic() + seconds
        while True:
            shown = self.read_text()
            if shown is not None and text in shown:
                return
            if time.monotonic() >= deadline:
                return
            time.sleep(readback.STEP_S)

    def _read_back(self, text: str) -> str | None:
        """The window's text once it holds what was typed, or its last answer.

        Windows applies the keys to the edit control on its own thread, so a single read
        straight after SendInput can land before the last characters do. The drafting run
        on the runner typed 78 characters, read 74, and refused a line that had in fact
        been typed: the refusal was right and the reading was early. This polls, in short
        steps, inside a deadline - and it still refuses when the text never arrives,
        because a check that waits for ever is a hang and one that accepts a prefix is
        the truncation it exists to catch.
        """
        deadline = time.monotonic() + readback.DEADLINE_S
        shown = self.read_text()
        while time.monotonic() < deadline:
            if shown is not None and text in shown:
                return shown
            time.sleep(readback.STEP_S)
            shown = self.read_text()
        return shown

    def read_text(self) -> str | None:
        """What the window's edit control holds, or None when it cannot be read."""
        if not self._resolve_window():
            return None
        user32 = self._user32()
        for klass in ("Edit", "RichEditD2DPT", "RichEdit20W"):
            control = user32.FindWindowExW(self.window, None, klass, None)
            if control:
                buffer = ctypes.create_unicode_buffer(4096)
                user32.SendMessageW(control, 0x000D, 4096, buffer)  # WM_GETTEXT
                return buffer.value
        return None

    def window_rect(self) -> tuple[int, int, int, int] | None:
        """The window's visible rectangle, title bar included, or None.

        GetWindowRect includes the invisible resize border Windows 10 and later
        put around a window, which shows up as a sliver of desktop in a crop.
        The compositor's own bounds do not.
        """
        if not self._resolve_window():
            return None
        rect = wintypes.RECT()
        try:
            dwm = ctypes.WinDLL("dwmapi")  # type: ignore[attr-defined]
            DWMWA_EXTENDED_FRAME_BOUNDS = 9
            if (
                dwm.DwmGetWindowAttribute(
                    wintypes.HWND(self.window), DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect)
                )
                == 0
                and rect.right > rect.left
            ):
                return (rect.left, rect.top, rect.right, rect.bottom)
        except Exception:
            pass
        if not self._user32().GetWindowRect(self.window, ctypes.byref(rect)):
            return None
        return (rect.left, rect.top, rect.right, rect.bottom)
