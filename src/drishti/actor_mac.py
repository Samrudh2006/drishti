"""The desktop actor on macOS: the same verbs, the same `run()`, Quartz underneath.

`DesktopActor` already decides what "open", "type", "press", "move" and "click" mean and
writes the acknowledgement for each. What changes per OS is only the five OS calls
underneath them, so this class overrides those and nothing else: the verb grammar, the
notes, the read-back policy and the refusal sentences are the base class's own code,
reached by inheritance rather than copied. That is the answer to "can the three actors
drift apart": the verbs cannot, because there is one copy of them.

Three things about macOS shape this file:

* **An app is opened by name, through `open`.** There is no PATH to search: `open -a
  "Safari"` is what a person does, and when it fails it says why on stderr, which is the
  sentence a refusal carries. A URL or a path is opened as itself.
* **A window is a CGWindowID, and its title may not be visible.** `kCGWindowOwnerName`
  is readable for every window; `kCGWindowName` needs the Screen Recording grant on
  macOS 10.15 and later. So an app is matched by its owner name first and its title
  second, and a window with no title is still a window - it is found, focused and
  clicked, it just cannot be named in a report.
* **Focus is an AX action, not a z-order change.** `AXRaise` plus setting the
  application's `AXFocusedWindow` is what brings a window to the front, and it needs the
  Accessibility grant like everything else here.

**This has not been executed on a Mac.** The decisions are proved against a fake Quartz
and a fake AX layer on every runner, and `scripts/ci/macos_desktop_check.py` measures
what a real macOS machine with nobody at it can establish. The rest needs a person to
grant Accessibility and run one command; until that happens this file is code, not a
claim, and docs/PLATFORMS.md says so.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from typing import Any

from drishti.engine.keys import KEY_CODES, normalize_key

from .act.events import OSEvent
from .act.macos import QuartzBackend
from .actor import PRESS_KEYS, DesktopActor, Unsupported, WindowsRefused

# CGWindowList option bits, from CGWindow.h. Only on-screen windows in the normal
# layer: the menu bar, the Dock and the desktop are windows too, and none of them is
# something a plan meant to click.
ON_SCREEN_ONLY = 1 << 0
EXCLUDE_DESKTOP_ELEMENTS = 1 << 4
NULL_WINDOW = 0
NORMAL_LAYER = 0

# How long to wait for a launched app to put a window on screen. A cold first launch of
# a big app is the slow case, and the base class already has the two numbers.
WINDOW_WAIT_S = 3.0


def _quartz() -> Any:
    import Quartz

    return Quartz


def _application_services() -> Any:
    from drishti.act import ax

    return ax


def _bounds(info: dict[str, Any]) -> tuple[int, int, int, int] | None:
    """A window's (left, top, right, bottom) from the dictionary Quartz returns."""
    box = info.get("kCGWindowBounds")
    if not isinstance(box, dict):
        return None
    try:
        x = float(box["X"])
        y = float(box["Y"])
        width = float(box["Width"])
        height = float(box["Height"])
    except (KeyError, TypeError, ValueError):
        return None
    if width <= 1 or height <= 1:
        return None
    return int(x), int(y), int(x + width), int(y + height)


class MacActor(DesktopActor):
    """Carries out the same five verbs on a macOS desktop."""

    def __init__(self, platform: str | None = None) -> None:
        if (platform or sys.platform) != "darwin":
            raise RuntimeError("the macOS actor drives a Mac; this is not one")
        self.window: int = 0
        self.title: str = ""
        self.exe: str = ""
        self.notes: list[str] = []
        self.candidates: tuple[str, ...] = ()
        self.pid: int = 0
        self._input: QuartzBackend | None = None
        self._q: Any = None
        self._started = time.monotonic()

    # -- plumbing -----------------------------------------------------------

    @property
    def quartz(self) -> Any:
        if self._q is None:
            self._q = _quartz()
        return self._q

    @property
    def input(self) -> QuartzBackend:
        if self._input is None:
            self._input = QuartzBackend(self.quartz)
        return self._input

    def _make_dpi_aware(self) -> None:
        """A Mac screen is already in points for Quartz; there is no per-process mode."""

    def _user32(self) -> Any:
        raise Unsupported("this is the macOS actor: there is no user32 here")

    def _kernel32(self) -> Any:
        raise Unsupported("this is the macOS actor: there is no kernel32 here")

    # -- the five OS calls --------------------------------------------------

    def _open(self, target: str) -> None:
        """Open an app by name, or a URL or a path as itself.

        `open` is the macOS launcher every person and every script uses; its exit code
        and stderr are the only honest answer to "is this app on this Mac", so a failure
        is refused with what it said rather than with a guess.
        """
        looks_like_address = "://" in target or target.startswith(("www.", "/", "~"))
        argv = ["open", target] if looks_like_address else ["open", "-a", target]
        try:
            done = subprocess.run(argv, capture_output=True, text=True, timeout=30)  # noqa: S603 - fixed argv
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise WindowsRefused(f"could not run open for {target!r}: {exc}") from exc
        if done.returncode != 0:
            said = (done.stderr or done.stdout or "").strip().splitlines()
            reason = said[-1] if said else f"open exited {done.returncode}"
            raise WindowsRefused(f"{target!r} is not on this Mac: {reason}")
        self.exe = "" if looks_like_address else target
        self.candidates = (os.path.basename(target).lower(),)
        self.notes.append(f"launched {' '.join(argv)}")
        deadline = time.monotonic() + self.window_wait(target)
        while time.monotonic() < deadline:
            time.sleep(0.25)
            if self._resolve_window():
                self.notes.append(f"window appeared: {self.title or self.window!r}")
                self._focus(self.window)
                time.sleep(0.3)
                return
        self.notes.append("no window yet; it is looked for again before the next step")

    def _type(self, text: str, *, preserve_focus: bool = False) -> int:
        """Type the text through the unicode path, whatever script it is in.

        Unlike Linux there is no clipboard branch: a CGEvents unicode string types
        Telugu, emoji and ASCII the same way, because it does not go through the
        keyboard layout at all.
        """
        if self.window and not preserve_focus:
            self._focus(self.window)
        self.input.post(OSEvent(kind="unicode", text=text))
        time.sleep(0.2)  # the application applies the keys before the next frame
        return len(text)

    def _press(self, key: str) -> None:
        if key not in PRESS_KEYS:
            raise Unsupported(f"the harness actor presses single keys, not {key!r}")
        # The plan's key name, read the way this platform reads it: "delete" rubs out
        # here and "backspace" is the same key, which is the convention engine/keys.py
        # already documents for macOS.
        canonical = normalize_key(key)
        if canonical is None or canonical not in KEY_CODES:
            raise Unsupported(f"{key!r} is not a key this Mac can press")
        self.input.post(OSEvent(kind="key_down", keycode=KEY_CODES[canonical], key=canonical))
        self.input.post(OSEvent(kind="key_up", keycode=KEY_CODES[canonical], key=canonical))
        time.sleep(0.05)

    def _point(self, x: int, y: int) -> None:
        self.input.post(OSEvent(kind="mouse_move", x=float(x), y=float(y)))

    def _click(self) -> None:
        q = self.quartz
        here = q.CGEventGetLocation(q.CGEventCreate(None))
        x, y = float(here.x), float(here.y)
        self.input.post(OSEvent(kind="mouse_down", x=x, y=y, button="left"))
        self.input.post(OSEvent(kind="mouse_up", x=x, y=y, button="left"))
        time.sleep(0.1)

    def _click_inside(self, window: int) -> None:
        rect = self.window_rect()
        if rect is None:
            return
        left, top, right, bottom = rect
        self._point((left + right) // 2, (top + bottom) // 2)
        self._click()

    # -- windows ------------------------------------------------------------

    def _windows(self) -> list[dict[str, Any]]:
        """Every normal on-screen window, front to back, as Quartz describes it."""
        q = self.quartz
        infos = q.CGWindowListCopyWindowInfo(ON_SCREEN_ONLY | EXCLUDE_DESKTOP_ELEMENTS, NULL_WINDOW)
        out: list[dict[str, Any]] = []
        for info in infos or []:
            if int(info.get("kCGWindowLayer", 0)) != NORMAL_LAYER:
                continue
            if _bounds(info) is None:
                continue
            out.append(dict(info))
        return out

    def _title(self, window: int) -> str:
        for info in self._windows():
            if int(info.get("kCGWindowNumber", 0)) == window:
                # Empty without the Screen Recording grant on 10.15+, which is not a
                # failure: the window is still found by its owner name.
                return str(info.get("kCGWindowName") or "")
        return ""

    def _matches(self, info: dict[str, Any], needle: str) -> bool:
        needle = needle.lower()
        owner = str(info.get("kCGWindowOwnerName") or "").lower()
        title = str(info.get("kCGWindowName") or "").lower()
        if not needle:
            return False
        return needle in owner or needle in title

    def _window_of(self, exe: str) -> int:
        """The frontmost window belonging to this app, or 0."""
        wanted = os.path.basename(exe).lower()
        for info in self._windows():  # front to back, so the first match is the one in front
            if self._matches(info, wanted):
                return int(info.get("kCGWindowNumber", 0))
        return 0

    def _frontmost(self) -> int:
        """The window in front that is not ours, for a target we cannot name.

        A URL opens in whichever browser the person has set as default, and that app is
        not known here. What is known is which window came to the front, which is the
        one a plan meant.
        """
        mine = os.getpid()
        for info in self._windows():
            if int(info.get("kCGWindowOwnerPID", 0)) != mine:
                return int(info.get("kCGWindowNumber", 0))
        return 0

    def _resolve_window(self) -> bool:
        if self.window:
            for info in self._windows():
                if int(info.get("kCGWindowNumber", 0)) == self.window:
                    self.title = str(info.get("kCGWindowName") or "")
                    self.pid = int(info.get("kCGWindowOwnerPID", 0))
                    return True
            self.window = 0
        found = self._window_of(self.exe) if self.exe else self._frontmost()
        if not found:
            return False
        self.window = found
        self.title = self._title(found)
        return True

    def refresh_window(self) -> bool:
        return self._resolve_window()

    def windows_of(self, exe: str) -> list[dict[str, object]]:
        wanted = os.path.basename(exe).lower()
        out: list[dict[str, object]] = []
        for info in self._windows():
            if not self._matches(info, wanted):
                continue
            rect = _bounds(info)
            if rect is None:
                continue
            out.append(
                {
                    "handle": int(info.get("kCGWindowNumber", 0)),
                    "title": str(info.get("kCGWindowName") or ""),
                    "rect": rect,
                    "pid": int(info.get("kCGWindowOwnerPID", 0)),
                }
            )
        return out

    def _focus(self, window: int) -> None:
        """Raise the window and make it the application's focused one.

        AX is the only way to do this without AppKit, and it is the same grant the tree
        read needs: a Mac that can read the screen can focus a window, and one that
        cannot is refused before any of this runs.
        """
        ax = _application_services()
        if not self.pid:
            for info in self._windows():
                if int(info.get("kCGWindowNumber", 0)) == window:
                    self.pid = int(info.get("kCGWindowOwnerPID", 0))
                    break
        if not self.pid:
            return
        app = ax.application(self.pid)
        if app is None:
            return
        for candidate in ax.windows(app):
            title = ax.text_attr(candidate, ax.TITLE)
            if title == self.title or not self.title:
                ax.perform(candidate, "AXRaise")
                ax.set_attribute(app, ax.FOCUSED_WINDOW, candidate)
                break

    def window_rect(self) -> tuple[int, int, int, int] | None:
        if not self._resolve_window():
            return None
        for info in self._windows():
            if int(info.get("kCGWindowNumber", 0)) == self.window:
                return _bounds(info)
        return None

    # -- read-back ----------------------------------------------------------

    def read_text(self) -> str | None:
        """What the focused control shows, read through AX.

        The polling is the base class's, inside `readback.DEADLINE_S`: an application
        applies our keys on its own run loop, so one read straight after posting them can
        land early. None still means "could not read" - no grant, nothing focused, a
        secure field - and the acknowledgement treats it that way rather than as success.
        """
        ax = _application_services()
        shown: str | None = ax.focused_text()
        return shown

    def close(self) -> None:
        if self._input is not None:
            self._input = None


def macos_actor() -> DesktopActor:
    """The actor for this session, refusing in words when the grant is missing."""
    from .act.macos import REFUSAL, available

    if not available():
        raise WindowsRefused(REFUSAL)
    return MacActor()


def have_actor() -> bool:
    """Whether a macOS actor can be built here: Quartz, and the post-events grant."""
    from .act.macos import available

    try:
        return available()
    except Exception:
        return False
