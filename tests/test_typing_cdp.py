"""Typing against a real page: three routes, exact read-back, Telugu included.

Real Chrome, real DOM, real input events - not mocks. What this proves is that each
route carries the text exactly; the speeds are in docs/TYPING.md.
"""

from __future__ import annotations

import json

import pytest

from drishti.browser.cdp import BrowserUnavailable, available, open_page

PAGE = "data:text/html,<input id=q placeholder=Search><textarea id=notes></textarea>"
SENTENCE = "open the downloads folder and sort it by date"
TELUGU = "నమస్కారం, ఎలా ఉన్నారు"
EMOJI = "done \U0001F44D"

pytestmark = pytest.mark.skipif(not available(), reason="no Chromium on this machine")


def set_value(page, text: str) -> None:  # type: ignore[no-untyped-def]
    page.evaluate(
        "(() => { const e = document.querySelector('#q'); e.focus(); e.value = %s; })()"
        % json.dumps(text)
    )


def clear(page) -> None:  # type: ignore[no-untyped-def]
    page.evaluate("(() => { document.querySelector('#q').value = ''; })()")


def open_once_more_if_chrome_was_slow():  # type: ignore[no-untyped-def]
    """Open the browser, once more if it could not start at all.

    `docs/CI-FLAKES.md` entry 1: on a loaded runner Chrome can miss the five seconds
    `browser/cdp.py` allows for `chrome.exe --version`, and the browser is declared
    unavailable before it ever opens a window. Seen on windows-shard (2) of run
    52103849356, where the other two parametrisations of this same test passed in the
    same run - so it is the start of the browser, not the typing. Retried rather than
    skipped, and the five-second bound is not raised: nothing here asserts how fast
    Chrome starts, so a larger bound would only move the flake to a slower day.
    """
    try:
        return open_page("about:blank", headless=True)
    except BrowserUnavailable:
        return open_page("about:blank", headless=True)


@pytest.fixture()
def page():  # type: ignore[no-untyped-def]
    chrome, opened = open_once_more_if_chrome_was_slow()
    try:
        opened.navigate(PAGE)
        yield opened
    finally:
        opened.close()
        chrome.close()


def test_the_value_route_carries_the_text_exactly(page) -> None:  # type: ignore[no-untyped-def]
    clear(page)
    set_value(page, SENTENCE)
    assert page.value_of("#q") == SENTENCE


def test_the_paste_route_carries_the_text_exactly(page) -> None:  # type: ignore[no-untyped-def]
    clear(page)
    page.focus("#q")
    page.type_text("#q", SENTENCE)
    assert page.value_of("#q") == SENTENCE


def test_character_by_character_carries_the_text_exactly(page) -> None:  # type: ignore[no-untyped-def]
    clear(page)
    page.focus("#q")
    for character in SENTENCE:
        page.type_text("#q", character)
    assert page.value_of("#q") == SENTENCE


@pytest.mark.parametrize("text", [TELUGU, EMOJI])
def test_telugu_and_emoji_survive_both_routes(page, text: str) -> None:  # type: ignore[no-untyped-def]
    clear(page)
    page.focus("#q")
    page.type_text("#q", text)
    assert page.value_of("#q") == text
    clear(page)
    set_value(page, text)
    assert page.value_of("#q") == text


def test_typing_into_the_textarea_does_not_touch_the_input(page) -> None:  # type: ignore[no-untyped-def]
    """Two fields on one page: the text goes in the one that was focused."""
    clear(page)
    page.focus("#notes")
    page.type_text("#notes", SENTENCE)
    assert page.value_of("#q") == ""
    assert page.value_of("#notes") == SENTENCE
