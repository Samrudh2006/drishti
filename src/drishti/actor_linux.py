"""The desktop actor on Linux: the same verbs, the same `run()`, X11 underneath.

`DesktopActor` already decides what every verb means - open, type, press, move,
click, double, drag, scroll, hold, release and wait - and writes the
acknowledgement for each. What changes per OS is only the OS calls underneath them,
so this class overrides those and nothing else:
the verb grammar, the notes, the window bookkeeping and the refusal sentences
are Windows' own code, reached by inheritance rather than copied. That is the
answer to "can the two actors drift apart": the verbs cannot, because there is
one copy of them; only the OS calls differ, and a test runs every verb here.

What Linux does not have yet, said rather than faked:

* Read-back after typing. Windows reads the edit control back through UI
  Automation and refuses a run whose text did not land. AT-SPI is the Linux
  equivalent and is not written yet, so `_read_back` returns None and the
  acknowledgement says how many characters were posted without claiming they
  arrived. Nothing here pretends a read happened.
* Window identity without a window manager. _NET_WM_PID is set by most toolkits
  and is used when it is there; Tk does not set it, so the fallback is the window
  title and WM_CLASS, which every X client sets.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from typing import Any, Callable

from drishti._x11 import X11, X11Error, open_display

from .act.events import OSEvent
from .act.linux import LinuxBackend
from .act.pacing import type_paced
from .actor import (
    KEY_SETTLE_S,
    MODIFIERS,
    DesktopActor,
    Unsupported,
    WindowsRefused,
    canonical_key,
)

# The names this backend's keysym table uses. The actor names keys the Windows way
# (a key called "win"), and X11 has no keysym by that name: the Super key is "cmd"
# in engine/keys.py, which is what the backend's table is keyed on.
_LINUX_KEYS = {"win": "cmd"}

# Windows executable names in actor.py's table mean nothing here; the Linux
# command is what a person would type. A name not in this table is tried as-is.
LINUX_COMMANDS = {
    "chrome": "google-chrome",
    "edge": "microsoft-edge",
    "notepad": "gedit",
    "explorer": "xdg-open",
    "calc": "gnome-calculator",
}


class LinuxActor(DesktopActor):
    """Carries out the same five verbs on an X11 desktop."""

    def __init__(self, platform: str | None = None) -> None:
        if not (platform or sys.platform).startswith("linux"):
            raise RuntimeError("the Linux actor drives an X11 desktop; this is not one")
        self.window: int = 0
        self.title: str = ""
        self.exe: str = ""
        self.notes: list[str] = []
        self.candidates: tuple[str, ...] = ()
        # What is held down between a `hold` and its `release`, as on Windows.
        self.held_button: str = ""
        self.held_keys: list[str] = []
        self._x: X11 = open_display()
        self._input: LinuxBackend | None = None
        self._started = time.monotonic()
        # The person taking the keyboard back, as the client knows it: typing asks
        # between pieces, so a long line can be stopped in the middle.
        self.interrupted: Callable[[], bool] = lambda: False

    # -- plumbing -----------------------------------------------------------

    @property
    def input(self) -> LinuxBackend:
        if self._input is None:
            self._input = LinuxBackend(self._x)
        return self._input

    def _make_dpi_aware(self) -> None:
        """X11 has no per-process DPI mode; the screen is already in pixels."""

    def _user32(self) -> Any:
        raise Unsupported("this is the Linux actor: there is no user32 here")

    def _kernel32(self) -> Any:
        raise Unsupported("this is the Linux actor: there is no kernel32 here")

    # -- the five OS calls --------------------------------------------------

    def _open(self, target: str) -> None:
        name, _, argument = target.partition(" ")
        name = name.strip()
        command = LINUX_COMMANDS.get(name.lower(), name)
        resolved = shutil.which(command)
        existing = self._window_of(command)
        if existing:
            self.window = existing
            self.title = self._title(existing)
            self._focus(existing)
            self.notes.append(f"focused the {command} window already open")
            return
        if resolved is None:
            raise WindowsRefused(f"{command} is not on this machine (not on PATH)")
        argv = [resolved]
        if argument.strip():
            argv.append(argument.strip())
        try:
            subprocess.Popen(argv, close_fds=True)  # noqa: S603 - a PATH-resolved command
        except OSError as exc:
            raise WindowsRefused(f"could not start {command}: {exc}") from exc
        self.exe = resolved
        self.candidates = (os.path.basename(resolved).lower(),)
        self.notes.append(f"launched {' '.join(argv)}")
        deadline = time.monotonic() + self.window_wait(resolved)
        while time.monotonic() < deadline:
            time.sleep(0.25)
            if self._resolve_window():
                self.notes.append(f"window appeared: {self.title!r}")
                self._focus(self.window)
                time.sleep(0.3)
                return
        self.notes.append("no window yet; it is looked for again before the next step")

    def _type(self, text: str, *, preserve_focus: bool = False) -> int:
        """Type the text: keys for what the layout can press, a paste for what it cannot.

        A character outside ASCII has no keycode here and the server types nothing
        for it (measured on Tk and GTK), so text that contains one goes through the
        clipboard instead: own the selection, answer the application's request, send
        the paste key, then hand the clipboard back to whoever had it.
        """
        if self.window and not preserve_focus:
            self._focus(self.window)
        if any(ord(ch) > 0x7E for ch in text):
            # A paste is one event and cannot be paced or interrupted: the toolkit
            # either takes the selection or it does not. Typed text can.
            from .act.clipboard_linux import type_text

            type_text(self._x, self.input, text)
            typed = len(text)
        else:
            typed = type_paced(
                text,
                lambda piece: self.input.post(OSEvent(kind="unicode", text=piece)),
                interrupted=self.interrupted,
            )
        time.sleep(0.2)  # the toolkit applies the keys before the next frame
        return typed

    def _linux_key(self, key: str) -> str:
        name = canonical_key(key)
        return _LINUX_KEYS.get(name, name)

    def _press(self, key: str) -> None:
        name = canonical_key(key)
        if name in MODIFIERS:
            raise Unsupported(
                f"press {key} on its own does nothing; hold {key} then release {key} holds it down"
            )
        self._key_down(name)
        self._key_up(name)
        time.sleep(KEY_SETTLE_S)

    def _chord(self, keys: list[str]) -> None:
        """Press a combination: the modifiers down, the key, then everything up.

        Windows builds one SendInput array for this. Here the same events are posted
        one at a time through XTest, so the order is the whole contract. Every name is
        checked before anything is posted: a chord that failed half way would leave
        Control held down and the next line would type into whatever shortcut that
        makes, which is worse than a refusal.
        """
        names = [canonical_key(key) for key in keys]
        modifiers = [name for name in names if name in MODIFIERS]
        mains = [name for name in names if name not in MODIFIERS]
        if not mains:
            raise Unsupported(
                f"press {'+'.join(keys)} names only modifiers; hold one and press another key with it"
            )
        for name in names:
            try:
                self.input._keycode(self._linux_key(name))
            except ValueError as exc:
                raise Unsupported(str(exc)) from None
        for name in modifiers:
            self._key_down(name)
        try:
            for name in mains:
                self._key_down(name)
                self._key_up(name)
        finally:
            for name in reversed(modifiers):
                self._key_up(name)
        time.sleep(KEY_SETTLE_S)

    def _key_down(self, key: str) -> None:
        self.input.post(OSEvent(kind="key_down", key=self._linux_key(key)))

    def _key_up(self, key: str) -> None:
        self.input.post(OSEvent(kind="key_up", key=self._linux_key(key)))

    def _mouse_down(self, button: str = "left") -> None:
        x, y = self._x.pointer()
        self.input.post(OSEvent(kind="mouse_down", x=x, y=y, button=button))

    def _mouse_up(self, button: str = "left") -> None:
        x, y = self._x.pointer()
        self.input.post(OSEvent(kind="mouse_up", x=x, y=y, button=button))

    def _clipboard_write(self, text: str) -> None:
        """Put text on the X clipboard with xclip, or refuse and say what is missing."""
        tool = shutil.which("xclip") or shutil.which("xsel")
        if tool is None:
            raise Unsupported(
                "this computer has neither xclip nor xsel, so nothing can be put on the clipboard"
            )
        command = (
            [tool, "-selection", "clipboard", "-in"]
            if tool.endswith("xclip")
            else [tool, "--clipboard", "--input"]
        )
        try:
            done = subprocess.run(command, input=text, text=True, timeout=5, check=False)
        except OSError as exc:
            raise Unsupported(f"the clipboard could not be written: {exc}") from None
        if done.returncode != 0:
            raise Unsupported(f"{tool} refused the text (exit {done.returncode})")

    def _clipboard_read(self) -> str:
        tool = shutil.which("xclip") or shutil.which("xsel")
        if tool is None:
            raise Unsupported(
                "this computer has neither xclip nor xsel, so the clipboard cannot be read"
            )
        command = (
            [tool, "-selection", "clipboard", "-out"]
            if tool.endswith("xclip")
            else [tool, "--clipboard", "--output"]
        )
        try:
            done = subprocess.run(command, capture_output=True, text=True, timeout=5, check=False)
        except OSError as exc:
            raise Unsupported(f"the clipboard could not be read: {exc}") from None
        if done.returncode != 0:
            raise Unsupported(f"{tool} refused to read the clipboard (exit {done.returncode})")
        return done.stdout

    def _wheel(self, lines_x: int, lines_y: int) -> None:
        """Turn the wheel by whole notches. The backend takes the same units."""
        if lines_y or lines_x:
            self.input.post(OSEvent(kind="scroll", dx=int(lines_x), dy=int(lines_y)))

    def _point(self, x: int, y: int) -> None:
        self.input.post(OSEvent(kind="mouse_move", x=float(x), y=float(y)))

    def _click(self, button: str = "left", count: int = 1) -> None:
        x, y = self._x.pointer()
        for _ in range(max(1, min(int(count), 3))):
            self.input.post(OSEvent(kind="mouse_down", x=x, y=y, button=button))
            self.input.post(OSEvent(kind="mouse_up", x=x, y=y, button=button))

    def _click_inside(self, window: int) -> None:
        rect = self.window_rect()
        if rect is None:
            return
        left, top, right, bottom = rect
        self._point((left + right) // 2, (top + bottom) // 2)

    # -- windows ------------------------------------------------------------

    def _windows(self) -> list[int]:
        """Top-level windows, topmost last, with the 1x1 placeholders dropped."""
        out = []
        for window in self._x.children():
            try:
                left, top, width, height = self._x.rect(window)
            except X11Error:
                continue
            if width <= 1 or height <= 1:
                continue
            # An unmapped window is not on screen: finding it would point the next
            # click at a place nobody can see, and focusing it raises BadMatch.
            if not self._x.is_mapped(window):
                continue
            out.append(window)
        return out

    def _title(self, window: int) -> str:
        try:
            return self._x.title(window)
        except X11Error:
            return ""

    def _visible_titles(self) -> list[tuple[int, str]]:
        """Every window on screen that has a title: what `wait window` looks through.

        The base class walks Windows' own window list; here the list is the X
        server's, which is the only one this actor can see. Without this override
        `wait window` waited its whole budget and then failed with "there is no
        user32 here", which is true and useless: the windows were right there.
        """
        found: list[tuple[int, str]] = []
        for window in self._windows():
            title = self._title(window)
            if title:
                found.append((window, title))
        return found

    def _matches(self, window: int, needle: str) -> bool:
        needle = needle.lower()
        name, klass = self._x.wm_class(window)
        if needle in (name.lower(), klass.lower()):
            return True
        if needle and needle in self._title(window).lower():
            return True
        return False

    def _window_of(self, exe: str) -> int:
        """The topmost window belonging to this app, or 0."""
        wanted = os.path.basename(exe).lower()
        wanted = LINUX_COMMANDS.get(wanted, wanted)
        found = 0
        for window in self._windows():
            if self._matches(window, wanted):
                found = window
        return found

    def _resolve_window(self) -> bool:
        if self.window:
            try:
                self._x.rect(self.window)
                return True
            except X11Error:
                self.window = 0
        if not self.exe:
            return False
        window = self._window_of(self.exe)
        if not window:
            return False
        self.window = window
        self.title = self._title(window)
        return True

    def refresh_window(self) -> bool:
        return self._resolve_window()

    def windows_of(self, exe: str) -> list[dict[str, object]]:
        wanted = os.path.basename(exe).lower()
        out: list[dict[str, object]] = []
        for window in self._windows():
            if not self._matches(window, wanted):
                continue
            left, top, width, height = self._x.rect(window)
            out.append(
                {
                    "handle": window,
                    "title": self._title(window),
                    "rect": (left, top, left + width, top + height),
                    "pid": self._x.pid(window),
                }
            )
        return out

    def _focus(self, window: int) -> None:
        self._x.raise_and_focus(window)

    def window_rect(self) -> tuple[int, int, int, int] | None:
        if not self.window:
            return None
        try:
            left, top, width, height = self._x.rect(self.window)
        except X11Error:
            return None
        return (left, top, left + width, top + height)

    # -- read-back ----------------------------------------------------------

    def read_text(self) -> str | None:
        """What the focused control shows, read over AT-SPI.

        The polling is the base class's: it reads in short steps inside
        readback.DEADLINE_S, because an application applies our keys on its own
        thread and one read straight after posting them can land early. None still
        means "could not read" - no accessibility bus, no gdbus, a password field -
        and the acknowledgement treats it that way rather than as a success.
        """
        from .act.atspi_linux import read_focused_text

        return read_focused_text()

    def close(self) -> None:
        if self._input is not None:
            self._input.close()
            self._input = None
        self._x.close()


def linux_actor() -> DesktopActor:
    """The actor for this session, refusing in words when there is no X server."""
    return LinuxActor()


def have_actor() -> bool:
    """Whether a Linux actor can be built here: an X display with XTest."""
    if not os.environ.get("DISPLAY"):
        return False
    try:
        from .act.linux import available

        return available()
    except Exception:
        return False
