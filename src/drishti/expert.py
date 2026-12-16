"""Instant expert: what this is, what the error means, and what to do next.

This is a reading task. A frame plus the accessibility tree is enough to answer
"what am I looking at" and "what does this error mean", and reading is reliable in
a way that clicking never is, which is why it is the job people actually want when
they are stuck.

Two rules shape it:

* **Never invent an explanation.** A known error gets a known answer, from a
  catalogue written by hand. An unknown one gets "I do not recognise this", plus
  what is actually on the screen and the one safe next step. A confident wrong
  explanation of an error is worse than "I do not know this one".
* **Name what it looked at.** Every explanation says which window and which words
  it read it from, so the user can see when the reading itself is wrong.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Sequence

from .structure.elements import Element

# ---------------------------------------------------------------------------
# The screen, as the reader hands it over
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Screen:
    """One look at the screen: the window, the tree, and any text read off it."""

    window_title: str = ""
    app: str = ""
    elements: Sequence[Element] = field(default_factory=tuple)
    text: str = ""
    url: str = ""

    def labels(self) -> list[str]:
        return [element.label() for element in self.elements if element.label()]

    def by_role(self, *roles: str) -> list[Element]:
        wanted = {role.lower() for role in roles}
        return [element for element in self.elements if element.role.lower() in wanted]

    def find(self, pattern: str) -> list[Element]:
        regex = re.compile(pattern, re.IGNORECASE)
        return [element for element in self.elements if regex.search(element.label())]

    def haystack(self) -> str:
        """Everything readable, for matching against the error catalogue."""
        parts = [self.window_title, self.url, self.text, " ".join(self.labels())]
        return "\n".join(part for part in parts if part)


# ---------------------------------------------------------------------------
# The catalogue: errors people actually meet, written by hand
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Known:
    """One recognised error: what it means, and the step that fixes it."""

    pattern: str
    name: str
    meaning: str
    next_step: str
    # A generic entry describes the shape of an error, so a specific cause inside
    # it wins: a traceback containing "No module named" is a missing package.
    generic: bool = False


CATALOGUE: tuple[Known, ...] = (
    Known(
        r"Traceback \(most recent call last\)",
        "a Python error",
        "the program stopped on an exception, and the last line of the trace is the "
        "actual error - the lines above it are the path it took to get there",
        "read the last line first: it names the error and the file it happened in",
        generic=True,
    ),
    Known(
        r"ModuleNotFoundError|No module named",
        "a missing Python package",
        "the code imports a package that is not installed in the environment that ran it, "
        "which is often a different environment from the one that installed it",
        "install that package into the same environment the script runs in, then run it again",
    ),
    Known(
        r"is not recognized as an internal or external command|command not found",
        "a command the shell cannot find",
        "the program is either not installed or not on PATH, so the shell has nothing to run",
        "check it is installed, then reopen the terminal so PATH is picked up",
    ),
    Known(
        r"Access is denied|Permission denied|EACCES|Errno 13",
        "a permission refusal",
        "the account running the command does not have write or read rights to that file or "
        "folder, so nothing is wrong with the file itself",
        "check which folder it is, and whether the file is open in another program",
    ),
    Known(
        r"FileNotFoundError|No such file or directory|cannot find the path",
        "a missing file or path",
        "the path in the error does not exist from where the program is running, which is "
        "usually a relative path resolving somewhere else than expected",
        "check the path as the program sees it, not as it looks in the folder window",
    ),
    Known(
        r"SSL|certificate verify failed|CERTIFICATE_VERIFY_FAILED",
        "a certificate problem",
        "the connection was refused because the certificate could not be verified - an expired "
        "certificate, a proxy, or a clock that is wrong",
        "check the date and time on this machine first; a wrong clock breaks every certificate",
    ),
    Known(
        r"connection refused|ECONNREFUSED|Failed to connect",
        "a refused connection",
        "nothing is listening on that address and port, so the service is not running or is on "
        "a different port",
        "check the service is running and that the port matches",
    ),
    Known(
        r"port .* is already in use|address already in use|EADDRINUSE",
        "a port already taken",
        "another program is already using that port, so this one cannot start",
        "stop the other program, or start this one on a different port",
    ),
    Known(
        r"out of memory|MemoryError|heap out of memory",
        "running out of memory",
        "the program asked for more memory than is available, so it was stopped",
        "close what is not needed, or give it less work at once",
    ),
    Known(
        r"No space left on device|disk is full",
        "a full disk",
        "the drive has no room left, so nothing more can be written",
        "free space on the drive the program writes to, which may not be the system drive",
    ),
    Known(
        r"Windows protected your PC|SmartScreen",
        "the Windows app warning",
        "Windows has not seen this program before, so it is asking before running it - it is a "
        "reputation warning, not a virus finding",
        "only continue if you know where the file came from; otherwise close it",
    ),
    Known(
        r"This app can.t run on your PC",
        "an architecture or version mismatch",
        "the program was built for a different kind of Windows than this machine",
        "get the 64-bit build for this Windows version",
    ),
    Known(
        r"merge conflict|CONFLICT \(content\)",
        "a git merge conflict",
        "two changes touched the same lines, so git stopped and is asking which version wins",
        "open the listed files, keep the lines you want, then commit the result",
    ),
    Known(
        r"\b40[13]\b|Forbidden|Unauthorized",
        "an authentication refusal from a server",
        "the server understood the request and refused it: 401 means not signed in, 403 means "
        "signed in but not allowed",
        "sign in again if it is 401; for 403 the account needs access, which no retry fixes",
    ),
    Known(
        r"\b404\b|Not Found",
        "a missing page or endpoint",
        "the address is right but nothing is there - a moved page, or a wrong path",
        "check the address, then look for the page from the site's own search",
    ),
    Known(
        r"\b50[023]\b|Internal Server Error|Bad Gateway",
        "a server-side failure",
        "the server itself failed, so nothing on this machine caused it",
        "wait and retry once; if it keeps failing it is their side, not yours",
    ),
    Known(
        r"rate limit|429|too many requests",
        "a rate limit",
        "the service is refusing more requests for a while because too many arrived",
        "wait a minute and try once, not in a loop",
    ),
)


def recognise(text: str) -> Known | None:
    """The most specific catalogue entry whose pattern appears in the text."""
    ordered = [known for known in CATALOGUE if not known.generic]
    ordered += [known for known in CATALOGUE if known.generic]
    for known in ordered:
        if re.search(known.pattern, text, re.IGNORECASE):
            return known
    return None


def has_traceback(text: str) -> bool:
    return bool(re.search(r"Traceback \(most recent call last\)", text))


# ---------------------------------------------------------------------------
# The explanation
# ---------------------------------------------------------------------------

_BUTTON_ROLES = ("button", "splitbutton")
_PRIMARY_HINTS = ("ok", "continue", "yes", "retry", "try again", "allow", "save", "next", "sign in", "install")
_SAFE_HINTS = ("cancel", "close", "no", "later", "not now", "dismiss")

DIALOG = "a dialog asking for a decision"
FORM = "a form waiting to be filled in"
LIST = "a list of things to choose from"
PAGE = "a page"


def _window_kind(screen: Screen) -> str:
    """What kind of thing this window is, from the roles it contains."""
    roles = {element.role.lower() for element in screen.elements}
    # Fields first: a login page with a Sign in button is a form, not a dialog,
    # even though it is small enough to look like one.
    if {"edit", "textbox"} & roles:
        return FORM
    if "combobox" in roles and len(screen.elements) > 3:
        return FORM
    if "dialog" in roles or ("button" in roles and len(screen.elements) <= 12):
        return DIALOG
    if {"list", "listitem", "tree", "treeitem", "table", "datagrid"} & roles:
        return LIST
    if screen.url:
        return PAGE
    return "a window"


def _primary_button(screen: Screen) -> Element | None:
    """The button a dialog is asking you to press, if it is obvious."""
    buttons = [element for element in screen.by_role(*_BUTTON_ROLES) if element.label()]
    for hint in _PRIMARY_HINTS:
        for button in buttons:
            if hint == button.label().strip().lower():
                return button
    return None


def _safe_button(screen: Screen) -> Element | None:
    for hint in _SAFE_HINTS:
        for button in screen.by_role(*_BUTTON_ROLES):
            if button.label().strip().lower() == hint:
                return button
    return None


@dataclass(frozen=True)
class Explanation:
    """What the user hears: three short lines and what it was read from."""

    what: str
    meaning: str
    next_step: str
    read_from: str
    recognised: bool
    language: str = "en"

    def lines(self) -> list[str]:
        return [self.what, self.meaning, self.next_step]

    def render(self) -> str:
        body = "\n".join(line for line in self.lines() if line)
        return f"{body}\n\n(read from: {self.read_from})"


def explain(screen: Screen, *, language: str = "en") -> Explanation:
    """Say what this is, what it means, and the next step. Honestly."""
    haystack = screen.haystack()
    kind = _window_kind(screen)
    app = screen.app or _app_from_title(screen.window_title)
    named = f"{app}" if app else ""
    title = " ".join(screen.window_title.split())

    known = recognise(haystack)
    if known is not None:
        what = f"This is {known.name}" + (f" in {named}" if named else "")
        if has_traceback(haystack) and not known.generic:
            what += ", inside a Python traceback"
        return Explanation(
            what=what + ".",
            meaning=f"{known.meaning.capitalize()}.",
            next_step=f"Next: {known.next_step}.",
            read_from=_read_from(screen, title),
            recognised=True,
            language=language,
        )

    # No error recognised: describe the window, and say what it cannot tell.
    what = f"This is {kind}" + (f" in {named}" if named else "")
    if title:
        what += f', titled "{title}"'
    what += "."
    buttons = [button.label() for button in screen.by_role(*_BUTTON_ROLES) if button.label()]
    if buttons:
        what += " It offers: " + ", ".join(buttons[:5]) + "."

    primary = _primary_button(screen)
    safe = _safe_button(screen)
    if primary is not None:
        step = f'Next: press "{primary.label()}" if that is what you meant'
        if safe is not None:
            step += f', or "{safe.label()}" to back out'
        step += "."
    elif screen.by_role("edit", "textbox"):
        step = "Next: type into the field, then press the button that submits it."
    elif screen.text.strip():
        step = "Next: tell me which line you want explained, and I will read it closely."
    else:
        step = "Next: tell me what you were trying to do, and I will point at the part that matters."

    meaning = (
        "I do not recognise an error on this screen."
        if not screen.text.strip()
        else "I do not recognise an error message here."
    )
    return Explanation(
        what=what,
        meaning=meaning + " I would rather say that than guess at one.",
        next_step=step,
        read_from=_read_from(screen, title),
        recognised=False,
        language=language,
    )


def _app_from_title(title: str) -> str:
    """`main.py - Visual Studio Code` -> `Visual Studio Code`."""
    text = " ".join(title.split())
    if " - " in text:
        return text.rsplit(" - ", 1)[-1].strip()
    if " — " in text:
        return text.rsplit(" — ", 1)[-1].strip()
    return ""


def _read_from(screen: Screen, title: str) -> str:
    parts: list[str] = []
    if title:
        parts.append(f'the window "{title}"')
    if screen.url:
        parts.append(f"the address {screen.url}")
    if screen.text.strip():
        first = " ".join(screen.text.split())[:80]
        parts.append(f'the text "{first}"')
    if screen.elements:
        parts.append(f"{len(screen.elements)} elements")
    return ", ".join(parts) if parts else "nothing readable on this screen"


def names_an_element(instruction: str, screen: Screen) -> Element | None:
    """The element an instruction points at, by name, for "explain the Save button"."""
    words = [word for word in re.findall(r"[A-Za-z0-9]+", instruction.lower()) if len(word) > 2]
    best: tuple[int, Element] | None = None
    for element in screen.elements:
        label = element.label().lower()
        if not label:
            continue
        score = sum(1 for word in words if word in label)
        if score and (best is None or score > best[0]):
            best = (score, element)
    return best[1] if best else None


def describe_element(element: Element) -> str:
    """One element, in words a person can use: its role and its name."""
    role = element.role.lower() or "element"
    label = element.label() or "(no name)"
    state = "" if element.enabled else ", currently disabled"
    value = f', showing "{element.value}"' if element.value else ""
    return f"{role} {label!r}{value}{state}"


def summary(screen: Screen) -> str:
    """A count of what the tree holds, for the report and for the pill."""
    counts: dict[str, int] = {}
    for element in screen.elements:
        counts[element.role.lower()] = counts.get(element.role.lower(), 0) + 1
    parts: Iterable[str] = (f"{role} x{count}" for role, count in sorted(counts.items()))
    return ", ".join(parts) if counts else "no elements"
