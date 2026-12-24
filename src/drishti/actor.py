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
- anything outside the verbs it carries out is refused rather than pretended, in a
  sentence that names what it could not do.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes
from typing import Any, Callable

from drishti import opening, readback, shortcuts
from drishti.engine import focusfield
from drishti.act import background
from drishti.act.pacing import type_paced
from drishti._win32 import OUR_TAG
from drishti.structure import win_text
from drishti import windowpick

__all__ = ["BackgroundRefused", "DesktopActor", "INPUT", "Unsupported", "WaitTimedOut"]

# The verbs Background mode can carry out by posting window messages. A click, a
# scroll, text and a single key are all messages a window handles; nothing else is.
POSTED_VERBS = frozenset({"click", "double", "type", "press", "scroll"})

# The verbs that are the pointer moving or the keyboard being held. Background mode
# refuses these instead of doing them with real input: the mode's whole promise is
# that neither happens, and a silent exception would make the promise false.
POINTER_VERBS = frozenset({"move", "drag", "hold", "release"})

# Every verb this actor carries out. The list is short because each one is a real
# capability with a proof behind it, not because the product only needs five: a
# person drags a slider, scrolls a page, right-clicks a file, presses Ctrl+S and
# waits for a window to appear, and a desktop agent that cannot do those cannot do
# most of what a desktop is for.
SUPPORTED = (
    "open",
    "type",
    "press",
    "move",
    "click",
    "double",
    "drag",
    "scroll",
    "hold",
    "release",
    "wait",
    # Not the screen at all: the shell and the filesystem. They are here because this
    # is the program with the person's own permissions, and because a build that has
    # to be run and a patch that has to land are work the screen is bad at.
    "run",
    "read",
    "write",
    "clipboard",
)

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
# Every key a line may name, as a Windows virtual-key code. PRESS_KEYS above is the
# named keys this actor has always pressed; this adds the letters, the digits and the
# function keys, because a chord is made of them: Ctrl+S is two of these and not a
# character, and a character event for "s" is not the same thing as the S key.
KEY_CODES: dict[str, int] = dict(PRESS_KEYS)
KEY_CODES.update({letter: ord(letter.upper()) for letter in "abcdefghijklmnopqrstuvwxyz"})
KEY_CODES.update({digit: ord(digit) for digit in "0123456789"})
KEY_CODES.update({f"f{n}": 0x70 + n - 1 for n in range(1, 25)})
KEY_CODES.update(
    {
        "insert": 0x2D,
        "capslock": 0x14,
        "printscreen": 0x2C,
        ";": 0xBA,
        "=": 0xBB,
        "+": 0xBB,
        ",": 0xBC,
        "-": 0xBD,
        ".": 0xBE,
        "/": 0xBF,
        "`": 0xC0,
        "[": 0xDB,
        "\\": 0xDC,
        "]": 0xDD,
        "'": 0xDE,
        "control": 0x11,
        "shift": 0x10,
        "option": 0x12,
        "win": 0x5B,
    }
)

# The other names a person or a model writes for the same key.
KEY_ALIASES = {
    "ctrl": "control",
    "ctl": "control",
    "alt": "option",
    "opt": "option",
    "cmd": "win",
    "super": "win",
    "meta": "win",
    "windows": "win",
    "enter": "return",
    "ret": "return",
    "esc": "escape",
    "del": "delete",
    "bksp": "backspace",
    "pgup": "pageup",
    "pgdn": "pagedown",
    "page_up": "pageup",
    "page_down": "pagedown",
    "arrowleft": "left",
    "arrowright": "right",
    "arrowup": "up",
    "arrowdown": "down",
    "spacebar": "space",
}

MODIFIERS = frozenset({"control", "shift", "option", "win"})


def canonical_key(name: str) -> str:
    """The name this actor presses for a key a line wrote."""
    key = str(name).strip().lower()
    return KEY_ALIASES.get(key, key)


def key_code(name: str) -> int:
    """The Windows virtual-key code for a key name, or a refusal that names it.

    Never zero: VK 0 is no key at all, so a guessed code posts nothing and reports a
    key press. A name this table does not know is refused by name instead.
    """
    key = canonical_key(name)
    if key not in KEY_CODES:
        raise Unsupported(f"{name!r} is not a key this actor can press")
    return KEY_CODES[key]


# The mouse buttons, as the flags Windows posts for each one.
MOUSE_DOWN = {"left": 0x0002, "right": 0x0008, "middle": 0x0020}
MOUSE_UP = {"left": 0x0004, "right": 0x0010, "middle": 0x0040}
INPUT_MOUSE = 0
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x01000
WHEEL_DELTA = 120

# A wheel notch moves about this many pixels of content, which is the number the
# brain's own input path uses: a line written for one route scrolls the same amount
# on the other.
SCROLL_PX_PER_LINE = 40

# How a drag is walked out. The ends are the line's, the points between are the
# application's: a slider, a text selection and a paint stroke all need the pointer
# to pass through the space, not to teleport across it.
DRAG_STEPS = 8
DRAG_STEP_PX = 25
MAX_DRAG_STEPS = 64
DRAG_STEP_S = 0.012
DRAG_HOLD_S = 0.05

# The pause after a key or a click, so the control has applied it before the next
# frame is read. Small enough not to be felt, long enough that a read-back is not
# racing the application.
KEY_SETTLE_S = 0.05
CLICK_SETTLE_S = 0.02

# How often a wait looks again, and the ceiling on any wait for a condition. Ten
# seconds is longer than a window takes to appear and shorter than a person's
# patience for a task that is not going to work.
WAIT_STEP_S = 0.1
WAIT_FOR_MS = 10_000
MAX_WAIT_FOR_MS = 20_000

# A command's ceiling. Long enough for a test suite or a build, short enough that a
# command waiting on a prompt nobody will answer does not hold the session for ever.
MAX_RUN_S = 60.0
MAX_RUN_OUTPUT = 4_000
# A file is read into the ack, not into the model: a megabyte of source is read to
# answer a question about four lines of it.
MAX_READ_BYTES = 200_000
MAX_READ_TEXT = 8_000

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


class TypingMismatch(WindowsRefused):
    """Input was sent and a readable field did not show what was sent."""

    def __init__(self, words: str) -> None:
        super().__init__(words)
        self.observed = {"via": "harness-actor", "read_back": readback.DIFFERS, "note": words}


class BackgroundRefused(RuntimeError):
    """A line Background mode will not carry out, with the code the brain routes on.

    A refusal is a real answer: the app needs the keyboard or the pointer for this
    step, or the point is not over the app at all, and the sentence names both the
    app and the reason so the person can decide what to do instead. It exists so
    that "cannot" never turns into "took the mouse anyway".
    """

    def __init__(self, code: str, words: str) -> None:
        super().__init__(words)
        self.code = code
        self.words = words


class WaitTimedOut(RuntimeError):
    """A wait reached its ceiling.

    It carries the code the brain routes on, because the two timeouts mean different
    things: text or a window that never appeared is a screen that is not in the state
    the line expected (`stale_target`), and a control that is still greyed out is a
    control that is still greyed out (`element_disabled`). A timeout reported as
    `bad_command` would tell the planner its line was wrong when the line was fine.
    """

    def __init__(self, code: str, words: str) -> None:
        super().__init__(words)
        self.code = code
        self.words = words


# What Windows starts through the shell rather than as a program image. A shortcut is
# the common one: the Start Menu is full of them, and the app index resolves a name to
# one whenever the machine has a shortcut and no App Paths entry for it.
SHELL_STARTED = (".lnk", ".url", ".appref-ms")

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


# The DLLs this module calls, loaded once at import rather than on first use.
#
# A `ctypes.WinDLL` is a lazy load, and one inside `DesktopActor.__init__` ran on whatever
# thread constructed the actor. On the Windows runner that was the client's carry-out
# thread, inside a garbage collection, and the load raised the breakpoint exception
# 0x80000003 inside `ctypes/__init__.py`: a call that can fault, in a constructor, at a
# moment nobody chose. Import happens once, on a known thread, before anything is running,
# so the constructor and the hot paths only ever call a handle that already exists. Same
# shape as the apartment warm-up: do the dangerous thing early, on a thread you chose.
if sys.platform == "win32":  # pragma: no cover - only Windows has these DLLs
    _USER32: Any = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
    _KERNEL32: Any = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    try:
        _SHCORE: Any = ctypes.WinDLL("shcore")  # type: ignore[attr-defined]
    except OSError:
        _SHCORE = None
    try:
        _DWMAPI: Any = ctypes.WinDLL("dwmapi")  # type: ignore[attr-defined]
    except OSError:
        _DWMAPI = None
else:
    _USER32 = None
    _KERNEL32 = None
    _SHCORE = None
    _DWMAPI = None


class DesktopActor:
    """Carries out `open`, `type`, `press`, `move` and `click` on a real desktop."""

    # What this actor can do beyond injecting input: the dispatcher asks this before it
    # offers Background mode at all, so a client that cannot post never promises it.
    posts_input = True

    def __init__(self, platform: str | None = None) -> None:
        if (platform or sys.platform) != "win32":
            raise RuntimeError("the desktop actor drives a real Windows desktop; this is not one")
        self.window: int = 0  # the window this actor opened or focused
        self.title: str = ""
        self.exe: str = ""  # the app it launched, for a window that shows up later
        # What the last open asked for, so the window it keeps is the one named by it
        # rather than the first window the app happened to put up.
        self._wanted: str = ""
        self.notes: list[str] = []  # what happened, in order, for the report
        self.candidates: tuple[str, ...] = ()  # window images to look for
        # What is being held down right now. `hold` and `release` are two lines and
        # the state lives between them, so it has to live somewhere: a drag is
        # press, move, move, release, and the middle of it is not a line.
        self.held_button: str = ""
        self.held_keys: list[str] = []
        # The control a verified write landed in, by handle. A second line of typing
        # in the same reply keeps the caret there instead of clicking inside the
        # window again: the click is what dismisses an autocomplete list and lands the
        # rest of the line in whatever the click selected.
        self.field: int = 0
        # The person taking the keyboard back, as the client knows it. Typing asks
        # this between pieces, so a long line can be stopped in the middle.
        self.interrupted: Callable[[], bool] = lambda: False
        self._make_dpi_aware()

    # -- the verbs ----------------------------------------------------------

    def run(self, cmd: dict[str, Any]) -> dict[str, Any]:
        """Carry out one command. Returns what was done, for the acknowledgement.

        The line is read by the same reader the dispatcher used to route it, so a
        verb means one thing in this program. Reading the text a second way here is
        how `click 40 50 right` would become a left click: the router would know the
        button and the actor would have parsed the numbers again and lost it.
        """
        line = str(cmd.get("line", ""))
        try:
            from .client.lines import BadLine, parse

            parsed = parse(line)
        except BadLine as bad:
            raise Unsupported(bad.words) from None
        verb, args = parsed.verb, parsed.args
        if verb not in SUPPORTED:
            raise Unsupported(f"the harness actor does not carry out {verb!r}")
        if str(cmd.get("mode") or "") == "background" and verb in POSTED_VERBS:
            # The whole promise of the mode is in this branch: the line becomes window
            # messages to the app it names, and if that cannot work the answer says so
            # rather than reaching for the real pointer.
            return self._run_posted(verb, args, cmd)
        if str(cmd.get("mode") or "") == "background" and verb in POINTER_VERBS:
            # These verbs are the pointer moving, and background mode never moves it.
            raise BackgroundRefused(
                background.NEEDS_POINTER,
                f"{verb} is a pointer gesture, and Background mode does not move the pointer. "
                "Run it in Drive mode.",
            )
        if verb == "open":
            target = str(args.get("target", ""))
            # Background mode starts the app without taking the focus from whatever the
            # person is doing. Windows may still bring a new window forward - that is
            # the shell's decision, not this program's - so the answer says what this
            # program did and does not claim the desktop stayed where it was.
            self._keep_focus = str(cmd.get("mode") or "") == "background"
            try:
                self._open(target)
            finally:
                self._keep_focus = False
            done: dict[str, Any] = {
                "via": "harness-actor",
                "did": f"open {target}",
                "window": self.title,
                "notes": self.notes,
            }
            if str(cmd.get("mode") or "") == "background":
                done["pointer"] = "untouched"
            return done
        if verb == "type":
            text = str(args.get("text", ""))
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
                raise TypingMismatch(
                    f"typed {typed} chars but the window shows {len(shown)} "
                    f"characters after waiting {readback.DEADLINE_S:.1f}s for the rest"
                )
            return {
                "via": "harness-actor",
                "did": f"typed {typed} chars into {self.title or 'the screen'}",
                **(readback.typing_observation(shown, text) if not preserve_focus else {}),
            }
        if verb == "press":
            keys = [str(key) for key in args.get("keys", [])]
            if not keys:
                raise Unsupported("press needs a key")
            if len(keys) == 1:
                self._press(keys[0])
                return {"via": "harness-actor", "did": f"pressed {keys[0]}"}
            self._chord(keys)
            return {"via": "harness-actor", "did": f"pressed {'+'.join(keys)}"}
        if verb in ("move", "click", "double"):
            x, y = int(args["x"]), int(args["y"])
            self._point(x, y)
            if verb == "click":
                self._click(str(args.get("button", "left")), int(args.get("count", 1)))
            elif verb == "double":
                self._click(str(args.get("button", "left")), 2)
            return {"via": "harness-actor", "did": f"{verb} {x} {y}"}
        if verb == "drag":
            points = [(int(px), int(py)) for px, py in args.get("points") or [(args["x1"], args["y1"]), (args["x2"], args["y2"])]]
            if len(points) < 2:
                raise Unsupported(f"drag needs two points: {line!r}")
            self._drag(points, str(args.get("button", "left")))
            return {
                "via": "harness-actor",
                "did": f"dragged {len(points)} points from {points[0]} to {points[-1]}",
            }
        if verb == "scroll":
            x, y = int(args["x"]), int(args["y"])
            self._point(x, y)
            self._scroll(int(args.get("dx", 0)), int(args.get("dy", 0)))
            return {
                "via": "harness-actor",
                "did": f"scrolled {args.get('dx', 0)},{args.get('dy', 0)} at {x},{y}",
            }
        if verb == "hold":
            return self._hold(str(args.get("key", "")))
        if verb == "release":
            return self._release(str(args.get("key", "")))
        if verb == "wait":
            return self._wait(args)
        if verb == "run":
            return self._run(args)
        if verb == "read":
            return self._read(args)
        if verb == "write":
            return self._write(args)
        if verb == "clipboard":
            return self._clipboard(args)
        raise Unsupported(f"{verb!r} is not a verb this actor carries out")

    # -- background mode ----------------------------------------------------

    def _post_desk(self) -> Any:
        """The Windows desk this actor posts through, built once, on this thread."""
        desk = getattr(self, "desk", None)
        if desk is None:
            from .act.win_post import WinDesk

            desk = WinDesk()
            self.desk = desk
        return desk

    def _post_keys(self) -> Any:
        """The key tables a posted keystroke needs, built once."""
        keys = getattr(self, "keys", None)
        if keys is None:
            from .act.win_post import WinKeys

            keys = WinKeys()
            self.keys = keys
        return keys

    def _background_target(self, cmd: dict[str, Any]) -> background.Target:
        """The app this line acts in, as a pid and a creation time.

        The app is the one the client was started with, or the window this actor
        opened when the client named none. A target whose window cannot be found is
        a refusal that names the app: posting to a guess is how a line lands in
        somebody else's window.
        """
        name = str(cmd.get("target_app") or "").strip()
        handle = 0
        if name:
            handle = self._window_of(name) or self._window_of(f"{name}.exe")
            if not handle:
                raise BackgroundRefused(
                    "no_target_app",
                    f"{name} has no window open, so Background mode has nothing to act in. "
                    "Open it, or name the app that is open.",
                )
            self.window = handle
            self.title = self._title(handle)
        else:
            handle = int(getattr(self, "window", 0) or 0)
            if not handle:
                raise BackgroundRefused(
                    "no_target_app",
                    "Background mode acts on one app, and none was named and none is open.",
                )
        owner = self._post_desk().owner(handle)
        if owner is None:
            raise BackgroundRefused(
                "no_target_app",
                f"the window of {name or 'the app'} cannot be read, so its process is unknown and nothing was posted.",
            )
        return background.Target(pid=owner[0], started=owner[1], name=self._post_desk().name(handle) or name)

    def _run_posted(self, verb: str, args: dict[str, Any], cmd: dict[str, Any]) -> dict[str, Any]:
        """Carry out one line by posting window messages, and say exactly how it went.

        Three outcomes, and each one is reported rather than absorbed:

        * posted - the messages went to a window the target owns. The answer says the
          pointer did not move and the focus did not change, because that is the claim
          the mode makes and the person is entitled to it in writing.
        * fell back - the app would not take the messages (Windows refused them, or a
          typed field never showed the text). The line is then carried out with real
          input, and the answer says the pointer moved and why.
        * refused - the line needs the keyboard or the pointer by its nature. Nothing
          is posted, nothing moves, and the sentence names the app and the reason.
        """
        target = self._background_target(cmd)
        poster = background.Poster(
            self._post_desk(), target, self._post_keys(), evidence=self._screen_state
        )
        report = self._post_one(poster, verb, args)
        observation: dict[str, str] = {}
        if report.how == background.POSTED and verb == "type":
            text = str(args.get("text", ""))
            report, observation = self._posted_text_landed(report, text, poster.typing_handle)
        if report.refused:
            raise BackgroundRefused(report.code, report.words)
        if report.fell_back:
            try:
                done = self.run({**cmd, "mode": "drive"})
            except TypingMismatch as mismatch:
                mismatch.observed.update(observation, via="hid-events", window=report.window,
                                         pointer="moved", because=report.words)
                raise
            done.update(observation)
            done["via"] = "hid-events"
            done["window"] = report.window
            done["pointer"] = "moved"
            done["because"] = report.words
            self.notes.append(f"fell back to real input: {report.words}")
            return done
        return {
            "via": "pid-events",
            "window": report.window,
            "pointer": "untouched",
            # Whether the app showed anything after the post. A click whose effect is not
            # on the screen - a Save that writes a file and leaves the window identical -
            # is still a click that worked, so this is not a failure; it is the difference
            # between a post that was seen to land and one that was not.
            "verified": "no" if report.code == background.POSTED_UNVERIFIED else "yes",
            "did": f"{verb} posted to {report.window}",
            # How many messages went and where, in the words the poster itself used:
            # "posted 3 messages to notepad.exe (pid 1) at (17, 13) in its own
            # coordinates". It was computed and then dropped, so a check could see the
            # pointer had stayed and not what had been posted.
            "words": report.words,
            **observation,
        }

    def _post_one(self, poster: background.Poster, verb: str, args: dict[str, Any]) -> background.Report:
        if verb in ("click", "double"):
            return poster.click(
                float(args["x"]),
                float(args["y"]),
                str(args.get("button", "left")),
                2 if verb == "double" else int(args.get("count", 1)),
            )
        if verb == "type":
            return poster.type(str(args.get("text", "")))
        if verb == "press":
            return poster.press([str(key) for key in args.get("keys", [])])
        if verb == "scroll":
            return poster.scroll(float(args["x"]), float(args["y"]), int(args.get("dx", 0)), int(args.get("dy", 0)))
        raise Unsupported(f"the harness actor does not carry out {verb!r} in background mode")

    def _posted_text_landed(
        self, report: background.Report, text: str, control: int
    ) -> tuple[background.Report, dict[str, str]]:
        """Only a readable mismatch on the control we posted to can justify Drive."""
        if not text:
            return report, {}
        shown = self._read_back(text, control=control)
        if shown is None:
            # A read that could not happen is not a read that failed, and the two look
            # the same in a log unless the answer says which window was read. The shipped
            # exe's self-test could not tell them apart either.
            observation = readback.typing_observation(None)
            if control:
                observation["posted_to"] = f"{control:#x}"
                if not self._edit_control(control):
                    observation["why_unreadable"] = (
                        f"the window the characters were posted to ({control:#x}) is not a text field, "
                        "so there was nothing to read the line back from"
                    )
            return background.refused(
                background.POST_REFUSED,
                f"I posted the line to {report.window} and could not read the field back, so I did not "
                "type it again: retyping a field I cannot read would either duplicate the line or "
                "overwrite whatever is already in it. Look at the window before relying on it.",
            ), observation
        if shown == text or text in shown:
            return report, readback.typing_observation(shown, text)
        if shown.strip():
            # The field holds something that is not our line. It may be the person's own
            # draft, so the one thing not to do is select it and type over it.
            return background.refused(
                background.POST_REFUSED,
                f"I posted the line to {report.window} and the field holds something else "
                f"({len(shown)} characters that are not the line I sent), so I did not type it "
                "again: replacing what is there could delete work that is not mine.",
            ), {"before_retry_read_back": readback.DIFFERS}
        return background.fell_back(
            report.window,
            f"{report.window} ignored posted text and the field is empty, so real input is the only way left",
        ), {"before_retry_read_back": readback.EMPTY}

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
            if _SHCORE is not None:
                _SHCORE.SetProcessDpiAwareness(2)
        except Exception:
            pass

    def _user32(self) -> Any:  # pragma: no cover - calls SendInput/user32, needs a Windows desktop

        # Loaded at import, never here: see the module-level block above.
        return _USER32

    def _kernel32(self) -> Any:  # pragma: no cover - calls SendInput/user32, needs a Windows desktop

        return _KERNEL32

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
        if os.path.isfile(target) and target.lower().endswith(SHELL_STARTED):
            target = self._through_the_shortcut(target)
            if not target:
                return
            # The path came out of the shortcut's own file, so it is one path whatever
            # this box says about it. Splitting it on a space would launch "C:\Program"
            # with the rest as an argument, and a wrong launch is worse than none.
            name, argument = target, ""
        elif os.path.isfile(target):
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
            if not getattr(self, "_keep_focus", False):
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
        self._wanted = argument.strip() or name
        # Acknowledge when the app is launched, not when its window appears: a
        # browser can take longer to paint than a client waits for an ack, and a
        # slow launch is not a failure. The window is found when it is needed.
        wait = self.window_wait(exe)
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            time.sleep(0.25)
            if self._resolve_window():
                self.notes.append(f"window appeared: {self.title!r}")
                if not getattr(self, "_keep_focus", False):
                    self._focus(self.window)
                time.sleep(0.3)  # let the window paint before the next frame
                return
        # Say what was up and why none of it was taken, so a run that ends without a
        # window says which window it refused rather than nothing at all.
        try:
            seen = [str(window.get("title") or "") for window in self.windows_of(exe)]
        except Exception:  # a note is never worth the run
            seen = []
        bubbles = [title for title in seen if windowpick.is_bubble(title)]
        if bubbles:
            self.notes.append(
                f"no window yet after {wait:.0f}s; {bubbles} is browser chrome, not the page"
            )
        else:
            self.notes.append(f"no window yet after {wait:.0f}s; it is looked for again before the crop")

    def _through_the_shortcut(self, shortcut: str) -> str:
        """The program a shortcut names, or "" when the shell has already started it.

        A `.lnk` is not a program image: CreateProcess refuses it with WinError 193, "not
        a valid Win32 application", which is what `open Notepad` got on the runner when
        the app index resolved the name to its Start Menu shortcut (run 50691555938,
        our-engine (typing) job 156419785716 - the line was refused and the frame had no
        window to photograph). The names this build already knows are started as the
        program itself, so its window is still found, focused and captured. Anything
        else goes to the shell, the way Explorer starts it; there is then no window of
        ours to wait for, and the note says which of the two happened.
        """
        target = shortcuts.target(shortcut)
        if target:
            # The program is started exactly as if the person had named it, so the window
            # is still found, focused and captured by the same code below: the shortcut
            # changes which program runs, and nothing about what happens after.
            self.notes.append(f"{shortcut} is a shortcut to {target}")
            return target
        stem = os.path.splitext(os.path.basename(shortcut))[0]
        known = EXECUTABLES.get(stem.lower(), "")
        if known:
            # A fallback, not the route. It covers the names in this build's table and not
            # the ones a person says - Word, VS Code, Spotify - so the file is read first,
            # and this only catches a shortcut that carries no local path at all.
            self.notes.append(f"{shortcut} names no program this can read; the name {known} is known here")
            return resolve_executable(known)
        opening.open_uri(shortcut)
        self.notes.append(f"opened the shortcut {shortcut} through the shell")
        return ""

    def _type(self, text: str, *, preserve_focus: bool = False) -> int:  # pragma: no cover - calls SendInput/user32, needs a Windows desktop

        """Type text as unicode key events, a few characters at a time.

        One SendInput carrying the whole line is more than a busy target's queue
        holds, and what it drops is characters: SendInput answers with the count it
        accepted, not with what the control kept, so a line that lost its middle
        looked typed. The pieces also give the person somewhere to interrupt that is
        not "before it starts". Returns how many characters went out.
        """
        if self.window and not preserve_focus and not self.field_keeps_focus():
            self._focus(self.window)
            self._click_inside(self.window)
            # The click put the caret wherever it landed, which is no longer the field
            # we knew.
            self.field = 0

        def send(piece: str) -> None:
            records = []
            for char in piece:
                records.append(key_record(scan=ord(char), flags=KEYEVENTF_UNICODE))
                records.append(key_record(scan=ord(char), flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
            array = (INPUT * len(records))(*records)
            sent = self._user32().SendInput(len(records), array, ctypes.sizeof(INPUT))
            if sent != len(records):
                error = ctypes.get_last_error() if hasattr(ctypes, "get_last_error") else "unknown"
                raise WindowsRefused(f"Windows took {sent} of {len(records)} key events (error {error})")

        typed = type_paced(text, send, interrupted=self.interrupted)
        # Windows applies the keys on the edit control's own thread, after SendInput
        # returns. The ordinary path reads the field back in `run()`, which already
        # polls. A confirmed write does not read the field back at all, so it waits
        # here, for what was actually sent: an interrupted line never shows the rest.
        if preserve_focus and typed:
            self._wait_until_shown(text[:typed])
            self.field = focusfield.focused_control() or 0
        return typed

    def field_keeps_focus(self) -> bool:
        """Whether the field a verified write landed in still has the caret.

        True only when this window is in front and the control that has keyboard
        focus is the one we typed into. That is the whole test: a field that still
        has the caret does not need clicking, and clicking it is what loses the
        suggestion list the next line was meant to pick from.
        """
        if not self.field or not self.window:
            return False
        if int(self._user32().GetForegroundWindow() or 0) != int(self.window):
            return False
        return focusfield.focused_control() == self.field

    def _press(self, key: str) -> None:  # pragma: no cover - calls SendInput/user32, needs a Windows desktop

        """Press and release one key, and check Windows took both events.

        A single modifier is refused rather than pressed: pressing and releasing
        Control on its own is not a keystroke, it is nothing, and the line that meant
        "hold it" is `hold`.
        """
        name = canonical_key(key)
        if name in MODIFIERS:
            raise Unsupported(
                f"press {key} on its own does nothing; hold {key} then release {key} holds it down"
            )
        vk = key_code(key)
        self._send_keys([key_record(vk=vk), key_record(vk=vk, flags=KEYEVENTF_KEYUP)])
        time.sleep(KEY_SETTLE_S)  # the control applies the key before the next frame

    # -- the shell, and the filesystem --------------------------------------

    def _run(self, args: dict[str, Any]) -> dict[str, Any]:
        """Run a command and answer with its exit code and what it printed.

        A non-zero exit is a real answer, not a failure of the verb: the build failed,
        and that is the result the person needs. A command that outlives its ceiling is
        stopped and reported as a timeout, because a verb that waits for ever is a
        session that never answers again.
        """
        command = str(args.get("command", ""))
        directory = str(args.get("dir") or "") or None
        if directory and not os.path.isdir(directory):
            raise Unsupported(f"{directory!r} is not a folder on this machine, so {command!r} was not run")
        started = time.monotonic()
        try:
            done = subprocess.run(  # noqa: S602 - the plan's own line, run where the person is
                command,
                shell=True,
                cwd=directory,
                capture_output=True,
                text=True,
                timeout=MAX_RUN_S,
                errors="replace",
            )
        except subprocess.TimeoutExpired:
            raise WaitTimedOut(
                "timeout", f"{command!r} was still running after {MAX_RUN_S:.0f} s and was stopped"
            ) from None
        except OSError as exc:
            raise Unsupported(f"{command!r} could not be started: {exc}") from None
        seconds = round(time.monotonic() - started, 2)
        return {
            "via": "harness-actor",
            "did": f"ran {command!r}: it exited {done.returncode} after {seconds} s",
            "exit_code": int(done.returncode),
            "stdout": (done.stdout or "")[:MAX_RUN_OUTPUT],
            "stderr": (done.stderr or "")[:MAX_RUN_OUTPUT],
            "seconds": seconds,
        }

    def _read(self, args: dict[str, Any]) -> dict[str, Any]:
        """Read a file, and answer with what is in it."""
        path = str(args.get("path", ""))
        if not os.path.isfile(path):
            raise Unsupported(f"{path!r} is not a file on this machine, so nothing was read")
        try:
            with open(path, "rb") as handle:
                raw = handle.read(MAX_READ_BYTES + 1)
        except OSError as exc:
            raise Unsupported(f"{path!r} could not be read: {exc}") from None
        truncated = len(raw) > MAX_READ_BYTES
        raw = raw[:MAX_READ_BYTES]
        return {
            "via": "harness-actor",
            "did": f"read {len(raw)} bytes from {path}",
            "text": raw.decode("utf-8", errors="replace")[:MAX_READ_TEXT],
            "bytes": len(raw),
            "truncated": truncated,
        }

    def _write(self, args: dict[str, Any]) -> dict[str, Any]:
        """Write a file, and say how much landed.

        The folder has to exist: a path whose folder is missing is a typo or a plan that
        assumed a directory, and creating the tree silently puts the file somewhere
        nobody will look.
        """
        path = str(args.get("path", ""))
        text = str(args.get("text", ""))
        folder = os.path.dirname(os.path.abspath(path))
        if not os.path.isdir(folder):
            raise Unsupported(f"the folder {folder!r} does not exist, so {path!r} was not written")
        try:
            with open(path, "w", encoding="utf-8", newline="") as handle:
                written = handle.write(text)
        except OSError as exc:
            raise Unsupported(f"{path!r} could not be written: {exc}") from None
        return {
            "via": "harness-actor",
            "did": f"wrote {written} characters to {path}",
            "bytes": len(text.encode("utf-8")),
        }

    def _clipboard(self, args: dict[str, Any]) -> dict[str, Any]:
        """Read the clipboard, or put text on it.

        This is how one app's answer reaches another app's box: a generated prompt copied
        out of a page and pasted into an editor is a paste, not a typing job, and typing a
        long answer character by character is slow and loses characters on a loaded
        machine.
        """
        operation = str(args.get("op") or "")
        if operation == "write":
            text = str(args.get("text", ""))
            self._clipboard_write(text)
            return {
                "via": "harness-actor",
                "did": f"put {len(text)} characters on the clipboard",
                "bytes": len(text.encode("utf-8")),
            }
        if operation == "read":
            text = self._clipboard_read()
            return {
                "via": "harness-actor",
                "did": f"read {len(text)} characters from the clipboard",
                "text": text[:MAX_READ_TEXT],
                "bytes": len(text.encode("utf-8")),
                "truncated": len(text) > MAX_READ_TEXT,
            }
        raise Unsupported(f"clipboard {operation!r} is not something this actor can do")

    def _clipboard_write(self, text: str) -> None:  # pragma: no cover - Windows only
        """Put text on the Windows clipboard as CF_UNICODETEXT."""
        user32 = self._user32()
        kernel32 = self._kernel32()
        GMEM_MOVEABLE = 0x0002
        CF_UNICODETEXT = 13
        data = (text + "\0").encode("utf-16-le")
        if not user32.OpenClipboard(None):
            raise WindowsRefused("the clipboard is open in another program, so nothing was put on it")
        try:
            if not user32.EmptyClipboard():
                raise WindowsRefused("the clipboard could not be emptied")
            handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
            if not handle:
                raise WindowsRefused("there was no memory to put the text on the clipboard")
            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                raise WindowsRefused("the clipboard memory could not be written")
            try:
                ctypes.memmove(pointer, data, len(data))
            finally:
                kernel32.GlobalUnlock(handle)
            if not user32.SetClipboardData(CF_UNICODETEXT, handle):
                raise WindowsRefused("Windows refused the text for the clipboard")
        finally:
            user32.CloseClipboard()

    def _clipboard_read(self) -> str:  # pragma: no cover - Windows only
        """What the Windows clipboard holds as text, or a refusal naming the reason."""
        user32 = self._user32()
        kernel32 = self._kernel32()
        CF_UNICODETEXT = 13
        if not user32.OpenClipboard(None):
            raise WindowsRefused("the clipboard is open in another program, so it could not be read")
        try:
            handle = user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                raise WindowsRefused("the clipboard holds no text")
            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                raise WindowsRefused("the clipboard memory could not be read")
            try:
                return str(ctypes.wstring_at(pointer))
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()

    # -- holding, and waiting ----------------------------------------------

    def _hold(self, key: str) -> dict[str, Any]:
        """Put a mouse button or a key down, and leave it down until `release`."""
        name = str(key)
        if name.startswith("mouse_"):
            button = name.split("_", 1)[1]
            if self.held_button:
                return {"via": "harness-actor", "did": f"the {self.held_button} button is already held"}
            self._mouse_down(button)
            self.held_button = button
            return {"via": "harness-actor", "did": f"holding the {button} button down"}
        held = canonical_key(name)
        if held in self.held_keys:
            return {"via": "harness-actor", "did": f"{held} is already held"}
        self._key_down(held)
        self.held_keys.append(held)
        return {"via": "harness-actor", "did": f"holding {held} down"}

    def _release(self, key: str) -> dict[str, Any]:
        """Let go of a button, a key, or everything that is down.

        A release with nothing held is refused rather than acknowledged: it means the
        line that was supposed to hold something did not, and saying "released" over
        an empty hand is the shape of a task that reports work it never did.
        """
        name = str(key)
        if name == "all":
            released: list[str] = []
            if self.held_button:
                self._mouse_up(self.held_button)
                released.append(f"the {self.held_button} button")
                self.held_button = ""
            for held in list(self.held_keys):
                self._key_up(held)
                released.append(held)
                self.held_keys.remove(held)
            said = f"released {', '.join(released)}" if released else "nothing was held"
            return {"via": "harness-actor", "did": said}
        if name.startswith("mouse_"):
            button = name.split("_", 1)[1]
            if self.held_button != button:
                raise Unsupported(f"the {button} button is not held, so there is nothing to release")
            self._mouse_up(button)
            self.held_button = ""
            return {"via": "harness-actor", "did": f"released the {button} button"}
        held = canonical_key(name)
        if held not in self.held_keys:
            raise Unsupported(f"{held} is not held, so there is nothing to release")
        self._key_up(held)
        self.held_keys.remove(held)
        return {"via": "harness-actor", "did": f"released {held}"}

    def _wait(self, args: dict[str, Any]) -> dict[str, Any]:
        """Wait for time to pass, or for the screen to reach the state a line expects."""
        kind = str(args.get("kind") or "ms")
        budget = int(args.get("ms") or 0)
        if kind == "ms":
            time.sleep(max(0, budget) / 1000)
            return {"via": "harness-actor", "did": f"waited {budget} ms"}
        budget = min(max(budget, 1), MAX_WAIT_FOR_MS)
        if kind == "window":
            needle = str(args.get("text", ""))
            waited = self._wait_until(
                lambda: self.window_titled(needle), budget, f"a window titled {needle!r}", "stale_target"
            )
            return {"via": "harness-actor", "did": f"a window titled {needle!r} appeared", "waited_ms": waited}
        if kind == "text":
            needle = str(args.get("text", ""))
            waited = self._wait_until(
                lambda: self.text_shown(needle), budget, f"the text {needle!r} on screen", "stale_target"
            )
            return {"via": "harness-actor", "did": f"the text {needle!r} appeared", "waited_ms": waited}
        if kind == "enabled":
            number = int(args.get("n") or 0)
            waited = self._wait_until(
                lambda: self.element_enabled(number),
                budget,
                f"element #{number} to become enabled",
                "element_disabled",
            )
            return {
                "via": "harness-actor",
                "did": f"element #{number} is enabled",
                "waited_ms": waited,
            }
        raise Unsupported(f"wait {kind!r} is not something this actor knows how to wait for")

    def _wait_until(
        self, check: Any, budget_ms: int, what: str, code: str
    ) -> int:  # pragma: no cover - the conditions are the screen
        """Look until `check` is true or the ceiling is reached; return how long it took.

        A reader that cannot run counts as "not yet" rather than as an exception: on a
        screen that is still loading the tree is often unreadable for a moment, and
        the answer to that is to look again, not to fail the line.
        """
        started = time.monotonic()
        deadline = started + budget_ms / 1000.0
        last_error = ""
        while True:
            try:
                if check():
                    return int((time.monotonic() - started) * 1000)
            except Exception as exc:  # a tree that cannot be read yet is not a verdict
                last_error = f" ({type(exc).__name__}: {exc})"
            if time.monotonic() >= deadline:
                raise WaitTimedOut(
                    code,
                    f"waited {budget_ms / 1000:.1f} s for {what} and it did not happen{last_error}",
                )
            time.sleep(WAIT_STEP_S)

    def window_titled(self, needle: str) -> bool:  # pragma: no cover - the screen
        """Whether a visible window's title contains this text."""
        target = str(needle).strip().lower()
        if not target:
            return False
        return any(target in title.lower() for _hwnd, title in self._visible_titles())

    def _visible_titles(self) -> list[tuple[int, str]]:  # pragma: no cover - Windows only
        """Every visible top-level window with a title, whoever owns it.

        The enumeration stays here and the names are asked of the helper. The callback
        only collects handles - doing anything else inside `EnumWindows` is what the
        callback-shape check forbids, because a window dying mid-enumeration faults
        inside the native call where no `except` can see it - and the names come back
        from the helper in one round trip rather than one per handle.
        """
        from .structure.reader import windows_now

        user32 = self._user32()
        found: list[tuple[int, str]] = []
        winfunctype = ctypes.WINFUNCTYPE  # type: ignore[attr-defined]  # Windows only
        callback = winfunctype(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        handles: list[int] = []

        def collect(hwnd: int, _param: int) -> bool:
            handles.append(int(hwnd))
            return True

        user32.EnumWindows(callback(collect), 0)
        try:
            titles = {int(window.hwnd): str(window.title) for window in windows_now()}
        except Exception:  # a name is never worth the run
            titles = {}
        for hwnd in handles:
            if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd):
                found.append((int(hwnd), titles.get(int(hwnd), "")))
        return found

    def _screen_state(self) -> tuple[Any, ...]:  # pragma: no cover - the screen
        """What the screen shows now, for a posted click's own evidence.

        The same reader the model is shown, reduced to the things a click can change: a
        control's identity, its words, its value, whether it is still enabled, and where
        it is. A dialog opening, a field filling, a control greying out or vanishing all
        move this; a click whose only effect is off the screen does not, and that is what
        makes the difference sayable.
        """
        return tuple(
            (
                str(getattr(element, "eid", "")),
                str(getattr(element, "name", "")),
                str(getattr(element, "value", "")),
                bool(getattr(element, "enabled", True)),
                getattr(element, "rect", None),
            )
            for element in self.elements_now()
        )

    def elements_now(self) -> list[Any]:  # pragma: no cover - the screen
        """The controls on screen now, as the reader sees them.

        The same reader the brain is shown, so a wait and the table the model reads
        cannot disagree about what is on the screen.
        """
        try:
            from drishti.structure.reader import read_elements

            return list(read_elements())
        except Exception:
            return []

    def text_shown(self, needle: str) -> bool:  # pragma: no cover - the screen
        """Whether this text is on screen, in the window's text or in its controls."""
        target = str(needle).strip().lower()
        if not target:
            return False
        shown = self.read_text()
        if shown and target in shown.lower():
            return True
        for element in self.elements_now():
            for name in ("name", "value", "title"):
                value = str(getattr(element, name, "") or "").lower()
                if value and target in value:
                    return True
        return False

    def element_enabled(self, number: int) -> bool:  # pragma: no cover - the screen
        """Whether the control numbered `number` is on screen now and not greyed out.

        The number is the one in the table the model was shown, rebuilt the same way
        it was built then, so `wait enabled #4` waits on the control `press #4` would
        press.
        """
        from .client import ax

        table = ax.numbered(self.elements_now())
        if number < 1 or number > len(table):
            return False
        return bool(getattr(table[number - 1], "enabled", False))

    def _point(self, x: int, y: int) -> None:  # pragma: no cover - calls SendInput/user32, needs a Windows desktop

        if not self._user32().SetCursorPos(int(x), int(y)):
            raise WindowsRefused(f"could not move the pointer to {x},{y}")

    def _mouse(self, flags: int, data: int = 0) -> INPUT:  # pragma: no cover - Windows only

        """One mouse record, marked as this program's.

        SendInput rather than mouse_event, for the same reason the keys are: the mark
        is what lets the client's own input monitor tell the agent's drag from a
        person taking the mouse, and a drag is the line where that distinction
        matters most - an untagged stroke can stop the task that is drawing it.
        """
        return INPUT(type=INPUT_MOUSE, u=_INPUTUNION(mi=MOUSEINPUT(0, 0, data, flags, 0, OUR_TAG)))

    def _send_mouse(self, records: list[INPUT]) -> None:  # pragma: no cover - Windows only

        if not records:
            return
        array = (INPUT * len(records))(*records)
        sent = self._user32().SendInput(len(records), array, ctypes.sizeof(INPUT))
        if sent != len(records):
            raise WindowsRefused(f"Windows took {sent} of {len(records)} mouse events")

    def _click(self, button: str = "left", count: int = 1) -> None:  # pragma: no cover - Windows only

        down, up = MOUSE_DOWN.get(button), MOUSE_UP.get(button)
        if down is None or up is None:
            raise Unsupported(f"{button!r} is not a mouse button this actor can press")
        records: list[INPUT] = []
        # A double click is two clicks with nothing between them, in one call: Windows
        # decides it was a double click by the clock, and anything slower is two clicks.
        for _ in range(max(1, min(int(count), 3))):
            records += [self._mouse(down), self._mouse(up)]
        self._send_mouse(records)
        time.sleep(CLICK_SETTLE_S)

    def _mouse_down(self, button: str = "left") -> None:  # pragma: no cover - Windows only

        flags = MOUSE_DOWN.get(button)
        if flags is None:
            raise Unsupported(f"{button!r} is not a mouse button this actor can press")
        self._send_mouse([self._mouse(flags)])

    def _mouse_up(self, button: str = "left") -> None:  # pragma: no cover - Windows only

        flags = MOUSE_UP.get(button)
        if flags is None:
            raise Unsupported(f"{button!r} is not a mouse button this actor can press")
        self._send_mouse([self._mouse(flags)])

    def _drag(self, points: list[tuple[int, int]], button: str = "left") -> None:

        """Press at the first point, walk through the rest, let go at the last.

        The button is released in a `finally`, because a drag that raises half way
        leaves a button held down on somebody's desktop and every later line in the
        session lands wrong. One held button is worth more than one honest exception.
        """
        x, y = points[0]
        self._point(x, y)
        self._mouse_down(button)
        time.sleep(DRAG_HOLD_S)
        try:
            for target in points[1:]:
                self._walk((x, y), target)
                x, y = target
        finally:
            self._mouse_up(button)
        time.sleep(CLICK_SETTLE_S)

    def _walk(self, start: tuple[int, int], end: tuple[int, int]) -> None:

        """Move from one point to another in small steps, as a hand would."""
        x1, y1 = start
        x2, y2 = end
        span = max(abs(x2 - x1), abs(y2 - y1))
        steps = max(DRAG_STEPS, min(MAX_DRAG_STEPS, span // DRAG_STEP_PX))
        for step in range(1, steps + 1):
            self._point(round(x1 + (x2 - x1) * step / steps), round(y1 + (y2 - y1) * step / steps))
            time.sleep(DRAG_STEP_S)

    def _wheel(self, lines_x: int, lines_y: int) -> None:  # pragma: no cover - Windows only

        """Turn the wheel by whole notches. Positive is away from the person."""
        records: list[INPUT] = []
        if lines_y:
            records.append(self._mouse(MOUSEEVENTF_WHEEL, data=int(lines_y) * WHEEL_DELTA))
        if lines_x:
            records.append(self._mouse(MOUSEEVENTF_HWHEEL, data=int(lines_x) * WHEEL_DELTA))
        self._send_mouse(records)

    def _scroll(self, dx: int = 0, dy: int = 0) -> None:  # pragma: no cover - Windows only

        """Scroll by pixel deltas, the way a plan writes them: positive dy is down.

        The plan thinks in pixels of content and the wheel thinks in notches pointing
        away from the person, so the sign flips here and nowhere else. A delta too
        small for one notch still turns one: a scroll that rounds to nothing is a
        line that reported it scrolled and moved nothing.
        """
        lines_y = -round(dy / SCROLL_PX_PER_LINE) if dy else 0
        lines_x = round(dx / SCROLL_PX_PER_LINE) if dx else 0
        if dy and lines_y == 0:
            lines_y = -1 if dy > 0 else 1
        if dx and lines_x == 0:
            lines_x = 1 if dx > 0 else -1
        self._wheel(lines_x, lines_y)

    def _send_keys(self, records: list[INPUT]) -> None:  # pragma: no cover - Windows only

        array = (INPUT * len(records))(*records)
        sent = self._user32().SendInput(len(records), array, ctypes.sizeof(INPUT))
        if sent != len(records):
            error = ctypes.get_last_error() if hasattr(ctypes, "get_last_error") else "unknown"
            raise WindowsRefused(f"Windows took {sent} of {len(records)} key events (error {error})")

    def _key_down(self, key: str) -> None:  # pragma: no cover - Windows only

        self._send_keys([key_record(vk=key_code(key))])

    def _key_up(self, key: str) -> None:  # pragma: no cover - Windows only

        self._send_keys([key_record(vk=key_code(key), flags=KEYEVENTF_KEYUP)])

    def _chord(self, keys: list[str]) -> None:  # pragma: no cover - Windows only

        """Press a combination: the modifiers down, the key, then everything up.

        Every name is checked before anything is posted. A chord that fails half way
        leaves Control held down, and the next line in the session types into
        whatever shortcut it makes - which is a worse outcome than a refusal.
        """
        names = [canonical_key(key) for key in keys]
        modifiers = [name for name in names if name in MODIFIERS]
        mains = [name for name in names if name not in MODIFIERS]
        if not mains:
            raise Unsupported(
                f"press {'+'.join(keys)} names only modifiers; hold one and press another key with it"
            )
        for name in names:  # a refusal before the first event, never halfway through
            key_code(name)
        records = [key_record(vk=key_code(name)) for name in modifiers]
        for name in mains:
            records += [key_record(vk=key_code(name)), key_record(vk=key_code(name), flags=KEYEVENTF_KEYUP)]
        records += [key_record(vk=key_code(name), flags=KEYEVENTF_KEYUP) for name in reversed(modifiers)]
        self._send_keys(records)
        time.sleep(KEY_SETTLE_S)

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
        """The window's name, read out of process, the way that cannot fault.

        `GetWindowTextW` dereferences the handle inside the call, so a window that dies
        between the length read and the text read faults - an access violation, which is
        not an exception and which no guard in front of it can prevent. `win_windows` was
        moved off that call for exactly this; this is the same fix in the last place it
        was still live. A window that has gone costs its name, not the process.

        The name is asked of the helper process, for the same reason the walk is: the
        helper is the only thing in this product that touches another program's window.
        A name read here would put UI Automation back in the process that has to survive
        the fault it can raise. A helper that is dead, or that does not list the handle,
        costs the name and not the run.
        """
        from .structure.reader import windows_now

        try:
            for window in windows_now():
                if int(window.hwnd) == int(hwnd):
                    return str(window.title)
        except Exception:  # a name is never worth the run
            return ""
        return ""
    def _window_of(self, exe: str) -> int:
        """Which of `exe`'s visible windows to act on, or 0 when none should be taken.

        Not simply the first one: see `windowpick.pick`. A browser can put up a bubble
        of its own above the page it was asked to open, and that bubble is the same
        process and just as visible as the page.
        """
        user32 = self._user32()
        kernel32 = self._kernel32()
        found: list[windowpick.Window] = []
        target = exe.lower()

        winfunctype = ctypes.WINFUNCTYPE  # type: ignore[attr-defined]  # Windows only
        callback = winfunctype(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        # Collect first: a process lookup inside the enumeration is an OpenProcess, a
        # read of another process's image path and a CloseHandle on every window on the
        # desktop, all of it inside a call native code makes.
        handles: list[int] = []

        def collect(hwnd: int, _param: int) -> bool:
            handles.append(int(hwnd))
            return True

        user32.EnumWindows(callback(collect), 0)
        for hwnd in handles:
            if not user32.IsWindowVisible(hwnd) or not user32.GetWindowTextLengthW(hwnd):
                continue
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            handle = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                continue
            try:
                size = wintypes.DWORD(1024)
                path = ctypes.create_unicode_buffer(1024)
                if kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
                    if path.value.lower().endswith(target):
                        rect = wintypes.RECT()
                        user32.GetWindowRect(hwnd, ctypes.byref(rect))
                        area = max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top)
                        found.append(windowpick.Window(handle=hwnd, title=self._title(hwnd), area=area))
            finally:
                kernel32.CloseHandle(handle)
        # Which of them is the window this open should keep is a rule with no Windows in
        # it: src/drishti/windowpick.py, and the case that made it necessary is a Chrome
        # "Restore pages?" bubble in front of the page that was just opened.
        return windowpick.pick(found, self._wanted)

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

        handles: list[int] = []

        def collect(hwnd: int, _param: int) -> bool:
            handles.append(int(hwnd))
            return True

        user32.EnumWindows(callback(collect), 0)
        for hwnd in handles:
            if not user32.IsWindowVisible(hwnd):
                continue
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            handle = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                continue
            try:
                size = wintypes.DWORD(1024)
                path = ctypes.create_unicode_buffer(1024)
                if not kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
                    continue
                if not path.value.lower().endswith(target):
                    continue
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
        return found

    def _focus(self, hwnd: int) -> None:
        user32 = self._user32()
        user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
        user32.BringWindowToTop(hwnd)
        self._wait_foreground(hwnd)

    def _wait_foreground(self, hwnd: int, seconds: float = 0.2) -> None:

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

    def _wait_until_shown(self, text: str, seconds: float = 0.3) -> None:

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

    def _read_back(self, text: str, *, control: int | None = None) -> str | None:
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
        read = self.read_text if control is None else lambda: self._posted_field_text(control)
        while True:
            shown = read()
            if (shown is not None and text in shown) or time.monotonic() >= deadline:
                return shown
            time.sleep(readback.STEP_S)

    def _edit_control(self, control: int) -> bool:
        """Whether a window is a classic text field, which is all WM_GETTEXT answers for."""
        try:
            return bool(win_text.edit_class(self._user32(), control))
        except Exception:
            return False

    def _posted_field_text(self, control: int) -> str | None:
        """Read the input recipient, never the first Edit child of another window.

        The handle is the one the characters were posted to - the caller passes it and
        there is no fallback to another control - and an empty answer is only believed
        when the control is one whose text a cross-process read can actually answer. A
        rich-text field answering zero means "I could not see it", not "it is empty", and
        reporting it as empty is what let a retype run over a field that already held the
        line: two copies of one line in the shipped exe's own self-test.
        """
        user32 = self._user32()
        if not control or not win_text.edit_class(user32, control):
            return None
        shown = win_text.read_edit_text(user32, control)
        if shown == "" and not win_text.classic_edit(user32, control):
            return None
        return shown

    def read_text(self) -> str | None:
        """What the window's edit control holds, or None when it cannot be read."""
        if not self._resolve_window():
            return None
        user32 = self._user32()
        find = user32.FindWindowExW
        win_text.pin(find, [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p], ctypes.c_void_p)
        for klass in win_text.EDIT_CLASSES:
            control = find(self.window, None, klass, None)
            if control:
                # A read that did not happen is None, never "" (a confirmed empty field).
                return win_text.read_edit_text(user32, control)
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
            dwm = _DWMAPI
            if dwm is None:
                return None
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
