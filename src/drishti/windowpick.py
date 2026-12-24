"""Which of an app's windows an open should keep.

A launch can put up more than one window. Chrome on a machine whose last session did not
close puts a "Restore pages?" bubble above the page, and both windows belong to
chrome.exe, so a rule that takes the first visible window of that process takes the
bubble - and the press that follows lands nowhere. Measured on a hosted Windows runner,
client-exe 51600591321: the actor's own note read `window appeared: 'Restore pages?'`,
and the press that followed searched that bubble's sixteen elements while the page
window it had just opened carried the document, the marker text and the button.

The rule here is the one a person would use: take the window named by what was asked
for, never take a browser's own chrome, and when several remain take the largest - the
frame with the page in it rather than a strip beside it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

# Titles that name a browser's own chrome rather than the thing that was opened. Chrome
# puts these up as top-level windows of the same process, so neither the process nor
# visibility separates them from the page.
BUBBLE_TITLES: tuple[str, ...] = (
    "restore pages?",
    "chrome didn't shut down correctly",
    "save password?",
    "sign in to chrome?",
    "chrome wants to",
    "update chrome",
    "set up chrome",
)


@dataclass(frozen=True)
class Window:
    """A visible top-level window: what it is called, and how much of the screen it is."""

    handle: int
    title: str
    area: int = 0


def is_bubble(title: str) -> bool:
    """Is this title one of a browser's own bubbles rather than the thing opened?"""
    lowered = (title or "").strip().lower()
    return any(lowered == bubble or lowered.startswith(bubble) for bubble in BUBBLE_TITLES)


def words_of(wanted: str) -> str:
    """The part of what was asked for that a window's title would carry.

    `open chrome https://example.com/report.html` is a page whose window is called
    after the page, not after the URL, so the tail without its extension is what can
    match: "report". An app named without an argument has nothing to match, and an
    empty answer here means the title rule simply does not apply.
    """
    text = (wanted or "").strip().rstrip("/")
    if not text:
        return ""
    tail = text.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    return tail.split("?", 1)[0].rsplit(".", 1)[0].strip().lower()


def carries(title: str, wanted: str) -> bool:
    """Does this window's title name what was asked for?"""
    word = words_of(wanted)
    return bool(word) and word in (title or "").lower()


def pick(windows: Iterable[Window], wanted: str = "") -> int:
    """The handle of the window to keep, or 0 when nothing worth taking is up.

    A bubble is never taken, even when it is the only window: a press aimed at browser
    chrome is worse than a run that says it found no window. Equal sizes keep the
    earliest handle seen, which is the topmost, because `max` returns the first maximum.
    """
    real = [window for window in windows if not is_bubble(window.title)]
    named = [window for window in real if carries(window.title, wanted)]
    if named:
        return max(named, key=lambda window: window.area).handle
    if real:
        return max(real, key=lambda window: window.area).handle
    return 0
