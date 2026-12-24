"""Which window an open keeps, when the app puts up more than one.

Measured on a hosted Windows runner, client-exe 51600591321: a task opened a local page
and the actor kept Chrome's "Restore pages?" bubble, because it was the first visible
window of chrome.exe. The page window was up at the same time, carrying the document,
the marker text and the button; the press that followed searched the bubble's sixteen
elements and found nothing.

`windowpick.pick` is the rule, with no Windows in it, so the case can be held here
rather than only on a runner. Each test below fails if its rule is removed.
"""

from __future__ import annotations

from pathlib import Path

from drishti import windowpick
from drishti.windowpick import Window, carries, is_bubble, pick, words_of

ROOT = Path(__file__).resolve().parents[1]


def test_a_browser_bubble_never_wins_over_the_page_window() -> None:
    """The measured fault: the bubble is first and the page is second."""
    bubble = Window(handle=1, title="Restore pages?", area=48_000)
    page = Window(handle=2, title="Drishti Page Probe - Google Chrome", area=900_000)
    assert pick([bubble, page], "file:///D:/a/drishti/page-probe/page.html") == 2


def test_a_window_named_by_what_was_asked_for_wins_over_a_bigger_one() -> None:
    other = Window(handle=1, title="Something else entirely", area=900_000)
    named = Window(handle=2, title="Untitled - Notepad", area=120_000)
    assert pick([other, named], "notepad") == 2


def test_a_bubble_alone_is_never_taken() -> None:
    """A press aimed at browser chrome is worse than a run that says it found no window."""
    assert pick([Window(handle=1, title="Restore pages?", area=48_000)], "page.html") == 0


def test_equal_windows_keep_the_topmost() -> None:
    first = Window(handle=7, title="Page A - Google Chrome", area=500_000)
    second = Window(handle=9, title="Page B - Google Chrome", area=500_000)
    assert pick([first, second], "") == 7


def test_the_largest_window_wins_when_nothing_is_named() -> None:
    strip = Window(handle=1, title="DevTools", area=20_000)
    page = Window(handle=2, title="Drishti Page Probe - Google Chrome", area=900_000)
    assert pick([strip, page], "") == 2


def test_the_words_of_a_page_are_its_tail_without_the_extension() -> None:
    assert words_of("https://example.com/report.html?x=1") == "report"
    assert words_of(r"C:\Users\me\notes.txt") == "notes"
    assert words_of("notepad") == "notepad"
    assert words_of("") == ""
    assert carries("notes.txt - Notepad", r"C:\Users\me\notes.txt")


def test_the_bubble_titles_are_a_named_set() -> None:
    assert is_bubble("Restore pages?")
    assert is_bubble("Chrome didn't shut down correctly")
    assert not is_bubble("Drishti Page Probe - Google Chrome")
    assert "restore pages?" in windowpick.BUBBLE_TITLES


def test_the_actor_asks_the_rule_rather_than_taking_the_first_window() -> None:
    """The rule is not allowed to be a function nobody calls."""
    source = (ROOT / "src" / "drishti" / "actor.py").read_text(encoding="utf-8")
    assert "windowpick.pick(found, self._wanted)" in source
    assert "return found[0] if found else 0" not in source
    assert "self._wanted = argument.strip() or name" in source
