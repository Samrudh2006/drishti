"""The instant grammar's settings and edges, pinned before it is rewritten.

`tests/test_engine_instant.py` is a good specification of what each phrase becomes:
what opens, what presses, what scrolls, what types, what is left to the model. What it
does not pin is the numbers the grammar is built on - how long "again" stays valid, how
far one notch is, how many notches or pages a request may ask for, how long an app name
may be - and those are what a person notices: "scroll down 40" going somewhere at all,
or "again" repeating a scroll from a minute ago.

Everything here was measured from the module as it stands.
"""

from __future__ import annotations

import pytest

from drishti import instant


def test_the_settings_the_grammar_runs_on() -> None:
    assert instant.REPEAT_WINDOW_S == 15.0
    assert instant.NOTCH_PX == 120
    assert instant.DEFAULT_NOTCHES == 3
    assert instant.MAX_NOTCHES == 30
    assert instant.MAX_OPEN_CHARS == 60
    assert instant.PAGE_FRACTION == 0.85
    assert instant.MAX_PAGES == 10


def test_a_scroll_with_no_number_is_the_default_notches() -> None:
    intent = instant.match("scroll down")
    assert intent is not None
    assert (intent.kind, intent.dy) == ("scroll", instant.DEFAULT_NOTCHES * instant.NOTCH_PX)


def test_a_scroll_at_the_maximum_is_allowed_and_one_past_it_is_not() -> None:
    """Not clamped: a number the grammar cannot honour goes to the model, which can
    ask what the person meant instead of scrolling somewhere arbitrary."""
    at = instant.match(f"scroll down {instant.MAX_NOTCHES}")
    assert at is not None and at.dy == instant.MAX_NOTCHES * instant.NOTCH_PX
    assert instant.match(f"scroll down {instant.MAX_NOTCHES + 1}") is None


def test_a_scroll_of_zero_is_not_a_scroll() -> None:
    assert instant.match("scroll down 0") is None


def test_a_page_scroll_at_the_maximum_is_allowed_and_one_past_it_is_not() -> None:
    at = instant.match(f"scroll down {instant.MAX_PAGES} pages")
    assert at is not None and at.pages == instant.MAX_PAGES
    assert instant.match(f"scroll down {instant.MAX_PAGES + 1} pages") is None


def test_again_is_inside_the_window_and_not_outside_it() -> None:
    inside = instant.match("again", last_scroll=(100.0, 0, -360), now=100.0 + instant.REPEAT_WINDOW_S - 0.1)
    assert inside is not None and inside.kind == "repeat"
    outside = instant.match("again", last_scroll=(100.0, 0, -360), now=100.0 + instant.REPEAT_WINDOW_S + 0.1)
    assert outside is None


def test_again_with_nothing_to_repeat_is_left_to_the_model() -> None:
    assert instant.match("again") is None
    assert instant.match("a little more") is None


def test_an_app_name_at_the_length_limit_opens_and_one_past_it_does_not() -> None:
    at = "a" * instant.MAX_OPEN_CHARS
    intent = instant.match(f"open {at}")
    assert intent is not None and intent.text == at
    assert instant.match("open " + "a" * (instant.MAX_OPEN_CHARS + 1)) is None


def test_the_phrases_are_case_insensitive_but_the_name_is_not() -> None:
    intent = instant.match("OPEN Chrome")
    assert intent is not None
    assert (intent.kind, intent.text) == ("open", "Chrome")


def test_a_polite_prefix_is_stripped_before_the_grammar_sees_it() -> None:
    for said in ("please scroll down", "hey drishti, scroll down", "can you scroll down"):
        intent = instant.match(said)
        assert intent is not None and intent.kind == "scroll", said


def test_a_shortcut_that_needs_a_browser_is_left_to_the_model_without_one() -> None:
    assert instant.match("reload") is None
    assert instant.match("reload", app="Google Chrome") is not None


def test_undo_needs_no_browser() -> None:
    assert instant.match("undo") is not None


def test_a_page_is_a_fraction_of_the_frame_and_keeps_some_context() -> None:
    intent = instant.match("scroll down a page")
    assert intent is not None
    (line,) = instant.plan(intent, 1000, 800)
    assert line == "scroll 500 400 0 " + str(int(800 * instant.PAGE_FRACTION))


def test_a_frame_with_no_size_is_an_error_not_an_empty_plan() -> None:
    intent = instant.match("scroll down")
    assert intent is not None
    with pytest.raises(instant.InstantError, match="no screen frame yet"):
        instant.plan(intent, 0, 800)


def test_a_click_needs_a_pointer() -> None:
    intent = instant.match("click")
    assert intent is not None
    with pytest.raises(instant.InstantError):
        instant.plan(intent, 800, 600)
    assert instant.plan(intent, 800, 600, (10, 20)) == ["click 10 20"]
