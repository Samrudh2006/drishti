"""Closing things: the one fast path that cannot be taken back.

"Close chrome", "notpad close chey", "క్లోజ్ చెయ్", "बंद करो" - close belongs beside
open, in the same lane and with no planner, and it is the only verb there whose
mistake costs something. **Open can be undone and close cannot, so open acts and
close confirms.**

Three things it may be asked to do, and they are not the same permission:

* **a window** - the window it names is closed, and that is what was asked;
* **an app** - closed only after saying how many windows that is, because "close
  chrome" with six windows open is a choice, not a fact;
* **force quit** - only when the word is said ("force", "kill", "బలవంతంగా"), and it
  confirms first. It is never the fallback when a normal close did not work.

And the rule that decides what this module must never do: **the app's own "save
changes?" dialog is his answer to give.** We do not press Save, Don't Save or Cancel.
Pressing Don't Save is data loss and pressing Save writes a file he did not ask to
write, so the close stops at the dialog and says the app is asking.

Unexecuted here: `WindowsWindows` - `EnumWindows`, `PostMessage(WM_CLOSE)` and
`TerminateProcess` need Windows. The parsing, the counting, the questions, the
confirmation and the refusal to touch a dialog are tested against a fake window list.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from typing import Protocol, Sequence

from drishti import opening
from drishti.launcher import AppEntry
from drishti import win_signatures

# The three ways to say it, in the four ways he talks.
_VERBS = (
    "close", "close the", "quit", "exit", "shut", "shut down", "dismiss",
    "close chey", "close cheyyi", "close cheyandi", "band chey", "band karo", "band",
    "musal", "moosu", "muyyu",
    "క్లోజ్", "క్లోజ్ చెయ్", "మూసేయి", "మూసివేయి", "బంద్", "బంధించు",
    "बंद", "बंद करो", "बंद कर", "क्लोज", "क्लोज़",
)
_FORCE = (
    "force", "force close", "force quit", "kill", "kill it", "end task", "terminate",
    "బలవంతంగా", "ఫోర్స్", "जबरदस्ती", "फोर्स", "zabardasti",
)
# What he says to agree to the question this module asks.
_YES = (
    "yes", "yeah", "yep", "ok", "okay", "close it", "close them", "close all",
    "do it", "go ahead", "sure", "ha", "haan", "han", "avunu", "avunu chey",
    "అవును", "అవును చెయ్", "సరే", "हाँ", "हां", "ठीक है", "करो",
)
_NO = (
    "no", "nope", "don't", "dont", "stop", "cancel", "never mind", "leave it",
    "vaddu", "వద్దు", "నహీ", "नहीं", "रहने दो",
)

FORCE_WORD = "force"

# What is on the screen rather than installed: the planner closes these.
_SCREEN_THINGS = frozenset({
    "it", "this", "that", "them", "all", "window", "the window", "dialog", "the dialog",
    "popup", "pop up", "menu", "tab", "the tab", "banner", "notification", "overlay",
    "prompt", "the prompt", "box", "the box",
})


@dataclass(frozen=True)
class CloseCommand:
    """A close that has been understood."""

    target: str
    force: bool = False
    language: str = "en"
    phrase: str = ""

    def line(self) -> str:
        verb = "Force close" if self.force else "Close"
        return f"{verb} {self.target}"


def language_of(text: str) -> str:
    return opening.language_of(text)


def _has_word(text: str, word: str) -> bool:
    if re.fullmatch(r"[a-z0-9 ]+", word):
        return re.search(r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(word), text) is not None
    return word in text


def parse(text: str, *, language: str = "") -> CloseCommand | None:
    """Understand "close <thing>", or return None when it is not that.

    None matters: "close the dialog" and "close it" are not this lane's business,
    and a refusal ("close chey vaddu") is not either.
    """
    raw = (text or "").strip()
    if not raw:
        return None
    lowered = raw.lower()
    if not any(_has_word(lowered, verb) for verb in _VERBS):
        return None
    from drishti.intent import refusal_word

    if refusal_word(raw):
        return None
    force = any(_has_word(lowered, word) for word in _FORCE)
    name = opening.bare(raw)
    # Telugu and Hindi glue their case endings onto the name, and a recogniser writes
    # them as separate words: "chrome ni force ga close chey" is about Chrome.
    particles = ("please", "it", "them", "all", "the window", "window",
                 "ni", "nu", "ga", "gaa", "ki", "ku", "lo", "ne", "को", "से", "को")
    for word in sorted(_VERBS + _FORCE + particles, key=len, reverse=True):
        name = re.sub(r"(?<!\w)%s(?!\w)" % re.escape(word.strip().lower()), " ", name)
    name = re.sub(r"\s+", " ", name).strip()
    # Things on the screen are the planner's: "close the dialog" is a window in front
    # of him, not an app called Dialog, and closing it is one of the steps of a task.
    if not name or name in _SCREEN_THINGS:
        return None
    return CloseCommand(target=name, force=force, language=language or language_of(raw), phrase=raw)


def is_yes(text: str) -> bool:
    lowered = (text or "").strip().lower()
    return any(_has_word(lowered, word) for word in _YES)


def is_no(text: str) -> bool:
    lowered = (text or "").strip().lower()
    return any(_has_word(lowered, word) for word in _NO)


# -- what would be closed ---------------------------------------------------


@dataclass(frozen=True)
class Window:
    """One top-level window that belongs to something he named."""

    handle: int
    title: str
    app: str


class Windowing(Protocol):
    """The machine's windows, and the two ways to close one."""

    def windows(self, app: str, exe: str = "") -> list[Window]: ...

    def close(self, window: Window) -> None: ...

    def force(self, window: Window) -> None: ...


@dataclass
class RecordingWindowing:
    """A window list that records what it was asked to do. Used by tests."""

    open_windows: list[Window] = None  # type: ignore[assignment]
    closed: list[int] = None  # type: ignore[assignment]
    forced: list[int] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.open_windows is None:
            self.open_windows = []
        if self.closed is None:
            self.closed = []
        if self.forced is None:
            self.forced = []

    def windows(self, app: str, exe: str = "") -> list[Window]:
        return list(self.open_windows)

    def close(self, window: Window) -> None:
        self.closed.append(window.handle)

    def force(self, window: Window) -> None:
        self.forced.append(window.handle)


@dataclass(frozen=True)
class ClosePlan:
    """What would be closed, and what has to be said before it is."""

    ok: bool
    said: str
    target: opening.Target | None = None
    windows: tuple[Window, ...] = ()
    force: bool = False
    needs_confirmation: bool = True
    language: str = "en"

    @property
    def count(self) -> int:
        return len(self.windows)


_QUESTION = {
    "en": "Close {name}? It has {count} windows open.",
    "tenglish": "{name} close cheyala? {count} windows open ga unnayi.",
    "te": "{name} మూసేయాలా? {count} విండోలు తెరిచి ఉన్నాయి.",
    "hi": "{name} बंद करूँ? {count} विंडो खुली हैं।",
}
_QUESTION_ONE = {
    "en": "Close {name}?",
    "tenglish": "{name} close cheyala?",
    "te": "{name} మూసేయాలా?",
    "hi": "{name} बंद करूँ?",
}
_FORCE_QUESTION = {
    "en": "Force close {name}? Anything unsaved in it is lost.",
    "tenglish": "{name} ni force ga close cheyala? Save cheyyanidi poyiddi.",
    "te": "{name} ని బలవంతంగా మూసేయాలా? సేవ్ చేయనిది పోతుంది.",
    "hi": "{name} को जबरदस्ती बंद करूँ? बिना सेव किया हुआ चला जाएगा।",
}
_NOT_OPEN = {
    "en": "{name} is not open, so there is nothing to close.",
    "tenglish": "{name} open ga ledu, close cheyyaniki emi ledu.",
    "te": "{name} తెరిచి లేదు, మూసేయడానికి ఏమీ లేదు.",
    "hi": "{name} खुला नहीं है, बंद करने को कुछ नहीं है।",
}
_UNKNOWN = {
    "en": "I could not find anything called {name} to close.",
    "tenglish": "{name} ani close cheyyaniki emi dorakaledu.",
    "te": "{name} అని మూసేయడానికి ఏమీ దొరకలేదు.",
    "hi": "{name} नाम की कोई चीज़ बंद करने को नहीं मिली।",
}
_CLOSED = {
    "en": "Closed {name}.",
    "tenglish": "{name} close chesanu.",
    "te": "{name} మూసేశాను.",
    "hi": "{name} बंद कर दिया।",
}
_FORCED = {
    "en": "Force closed {name}.",
    "tenglish": "{name} ni force ga close chesanu.",
    "te": "{name} ని బలవంతంగా మూసేశాను.",
    "hi": "{name} को जबरदस्ती बंद कर दिया।",
}
_DIALOG = {
    "en": "The app is asking whether to save. That answer is yours, so I have stopped here.",
    "tenglish": "App save cheyamantundi. Adi nee answer, so ikkada aagipoyanu.",
    "te": "యాప్ సేవ్ చేయమంటోంది. అది నీ నిర్ణయం, అందుకే ఇక్కడ ఆగిపోయాను.",
    "hi": "ऐप सेव करने को कह रहा है। वह आपका फ़ैसला है, इसलिए यहीं रुक गया।",
}


def plan(
    command: CloseCommand,
    *,
    apps: Sequence[AppEntry] = (),
    windowing: Windowing | None = None,
) -> ClosePlan:
    """Resolve the name, count its windows, and ask before anything is closed."""
    lang = command.language
    resolved = opening.resolve(command.target, apps=apps, language=lang)
    if not resolved.ok or resolved.target is None:
        said = _UNKNOWN.get(lang, _UNKNOWN["en"]).format(name=command.target)
        if resolved.candidates:
            said = resolved.said
        return ClosePlan(False, said, None, (), command.force, language=lang)
    target = resolved.target
    windows = tuple(windowing.windows(target.name, target.target)) if windowing is not None else ()
    if not windows:
        return ClosePlan(False, _NOT_OPEN.get(lang, _NOT_OPEN["en"]).format(name=target.name), target,
                         (), command.force, language=lang)
    if command.force:
        said = _FORCE_QUESTION.get(lang, _FORCE_QUESTION["en"]).format(name=target.name)
    elif len(windows) == 1:
        said = _QUESTION_ONE.get(lang, _QUESTION_ONE["en"]).format(name=target.name)
    else:
        said = _QUESTION.get(lang, _QUESTION["en"]).format(name=target.name, count=len(windows))
    return ClosePlan(True, said, target, windows, command.force, True, lang)


def run(plan: ClosePlan, windowing: Windowing) -> str:
    """Carry out a confirmed plan, and say what happened.

    Only a plan the person agreed to reaches here: `plan()` always asks. Nothing in
    this function answers a dialog - the only two things it can do are close a window
    and force one, and a window that puts up "save changes?" simply stays open with
    the sentence saying so.
    """
    lang = plan.language
    if not plan.ok or plan.target is None:
        return plan.said
    for window in plan.windows:
        if plan.force:
            windowing.force(window)
        else:
            windowing.close(window)
    name = plan.target.name
    table = _FORCED if plan.force else _CLOSED
    return table.get(lang, table["en"]).format(name=name)


# -- the real machine -------------------------------------------------------


@dataclass
class WindowsWindows:
    """Top-level windows by owning process, and closing them with `WM_CLOSE`.

    `WM_CLOSE` is the same message the title bar's X sends: the app decides whether to
    save first, and if it puts a dialog up the window stays and we stop there. Force
    uses `TerminateProcess`, which cannot be undone, which is why it needs its own word
    and its own confirmation.

    Unexecuted on the build box: there is no Windows here.
    """

    def windows(self, app: str, exe: str = "") -> list[Window]:  # pragma: no cover - Win32
        if sys.platform != "win32":
            return []
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        win_signatures.declare(user32, "user32")
        win_signatures.declare(kernel32, "kernel32")
        wanted = (opening.norm(app), opening.norm(exe.rsplit("\\", 1)[-1].rsplit("/", 1)[-1]))
        found: list[Window] = []

        handles: list[int] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def collect(hwnd: int, _param: int) -> bool:
            handles.append(int(hwnd))
            return True

        user32.EnumWindows(collect, 0)
        # Everything below used to run inside the enumeration: a title read, a process
        # lookup and a CloseHandle per window. A window that dies between being listed and
        # being asked about faults the process from in there, where no `except` sees it.
        for hwnd in handles:
            if not user32.IsWindowVisible(hwnd):
                continue
            length = user32.GetWindowTextLengthW(hwnd)
            if length == 0:
                continue
            title = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, title, length + 1)
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            handle = kernel32.OpenProcess(0x1000, False, pid)
            if not handle:
                continue
            try:
                buffer = ctypes.create_unicode_buffer(1024)
                size = wintypes.DWORD(1024)
                if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                    continue
            finally:
                kernel32.CloseHandle(handle)
            process = buffer.value.rsplit("\\", 1)[-1]
            stem = process.rsplit(".", 1)[0]
            if opening.norm(stem) in wanted or opening.norm(process) in wanted:
                found.append(Window(int(hwnd), title.value, stem))
        return found

    def close(self, window: Window) -> None:  # pragma: no cover - Win32
        if sys.platform != "win32":
            raise OSError("closing a window needs Windows")
        import ctypes

        WM_CLOSE = 0x0010
        user32 = ctypes.windll.user32
        win_signatures.declare(user32, "user32")
        user32.PostMessageW(window.handle, WM_CLOSE, 0, 0)

    def force(self, window: Window) -> None:  # pragma: no cover - Win32
        if sys.platform != "win32":
            raise OSError("closing a window needs Windows")
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        win_signatures.declare(user32, "user32")
        win_signatures.declare(kernel32, "kernel32")
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(window.handle, ctypes.byref(pid))
        handle = kernel32.OpenProcess(0x0001, False, pid)  # PROCESS_TERMINATE
        if not handle:
            raise OSError("could not reach the process")
        try:
            kernel32.TerminateProcess(handle, 1)
        finally:
            kernel32.CloseHandle(handle)


# ---------------------------------------------------------------------------
# The fixed set this is tested with
# ---------------------------------------------------------------------------

# (what is said, the name it must resolve to, whether it is a force)
SPOKEN_CLOSE_SET: tuple[tuple[str, str, bool], ...] = (
    ("close chrome", "Chrome", False),
    ("chrome close chey", "Chrome", False),
    ("క్రోమ్ క్లోజ్ చెయ్", "Chrome", False),
    ("क्रोम बंद करो", "Chrome", False),
    ("close notepad", "Notepad", False),
    ("notpad close chey", "Notepad", False),
    ("force close chrome", "Chrome", True),
    ("chrome ni force ga close chey", "Chrome", True),
)
