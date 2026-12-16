"""What the instant grammar matches, what it refuses, and what it turns into.

The instant path is the one place a sentence becomes keystrokes without a model,
so both halves matter: what it claims (a phrase it should have left to the
planner is a wrong click) and what it plans (a scroll that lands on the pointer
instead of the centre is the whole point of knowing where the pointer is).

Pinned against the vendored module; the module is named once so the same tests
run after it moves.
"""

from __future__ import annotations

import importlib
import os
from typing import Any

import pytest

INSTANT = os.environ.get("DRISHTI_INSTANT_MODULE", "vendored.instant")


def inst() -> Any:
    return importlib.import_module(INSTANT)


def match(text: str, **kw: Any) -> Any:
    return inst().match(text, **kw)


# ------------------------------------------------------------------ what it opens


def test_a_bare_domain_opens_as_a_link() -> None:
    got = match("open example.com")
    assert (got.kind, got.text) == ("open", "https://example.com")


def test_a_quoted_address_is_taken_as_written() -> None:
    got = match('open "example.com/a b"')
    assert got.kind == "open"


def test_an_app_name_opens_as_a_name_and_loses_its_trailing_word() -> None:
    assert match("open Notes").text == "Notes"
    assert match("open the Notes app").text == "Notes"
    assert match("open my Documents folder").text == "Documents"


def test_a_sentence_that_merely_starts_with_open_goes_to_the_model() -> None:
    assert match("open the settings and turn on dark mode") is None
    assert match("open a new tab") is None, "that is the new-tab shortcut, not an app called 'a new tab'"
    assert match("open the window") is None


def test_an_app_name_that_is_too_long_or_has_odd_characters_goes_to_the_model() -> None:
    assert match("open " + "x" * 61) is None
    assert match("open one two three four five") is None
    assert match("open Notes; rm -rf /") is None


# --------------------------------------------------------------- what it presses


def test_the_tab_shortcuts_are_control_tab_and_its_reverse() -> None:
    assert match("next tab").keys == ("control", "tab")
    assert match("previous tab").keys == ("control", "shift", "tab")
    assert match("switch to the next tab").keys == ("control", "tab")


def test_zoom_follows_the_platform_it_is_told() -> None:
    assert match("zoom in", platform="macos").keys == ("cmd", "=")
    assert match("zoom in", platform="windows").keys == ("control", "=")
    assert match("zoom out", platform="linux").keys == ("control", "-")


def test_the_browser_shortcuts_need_a_browser() -> None:
    assert match("find", app="Safari", platform="macos").keys == ("cmd", "f")
    assert match("find", app="Notes", platform="macos") is None, "cmd+f in Notes is not find-on-page"
    assert match("find", app=None) is None


def test_undo_is_not_browser_only() -> None:
    assert match("undo", app="Notes", platform="linux").keys == ("control", "z")
    assert match("undo", app="Notes", platform="macos").keys == ("cmd", "z")


def test_a_browser_is_recognised_by_name_and_by_family() -> None:
    is_browser = inst().is_browser
    assert is_browser("Safari") and is_browser("Google Chrome Canary") and is_browser("Firefox")
    assert is_browser("msedge.exe") and is_browser("Brave Browser")
    assert not is_browser("Notes") and not is_browser(None) and not is_browser("")


def test_a_quoted_word_is_never_a_shortcut() -> None:
    assert match('type "undo"').kind == "type"
    assert match("type 'find'").text == "find", "a quoted body is text, never the command of the same name"


def test_press_takes_a_chord_and_refuses_a_paragraph() -> None:
    assert match("press cmd+shift+4").keys == ("cmd", "shift", "4")
    assert match("press the cmd+f key").keys == ("cmd", "f")
    assert match("press " + " ".join(["a"] * 6)) is None
    assert match("press the key cmd+f") is None, "the trailing-word form is what it understands, not the leading one"


# ---------------------------------------------------------------- what it scrolls


def test_a_scroll_is_three_notches_of_a_hundred_and_twenty_pixels() -> None:
    got = match("scroll down")
    assert (got.kind, got.dy) == ("scroll", 3 * 120)
    assert match("scroll up 2").dy == -2 * 120
    assert match("scroll down 0") is None
    assert match("scroll down 31") is None


def test_a_little_scroll_is_one_notch_and_a_lot_is_eight() -> None:
    assert match("scroll down a little").dy == 120
    assert match("scroll up a lot").dy == -8 * 120
    assert match("scroll down a bit").dy == 120


def test_a_page_scroll_is_a_fraction_of_the_frame_not_pixels() -> None:
    assert match("scroll down a page").pages == 1.0
    assert match("scroll up half a page").pages == -0.5
    assert match("page down").pages == 1.0
    assert match("page up").pages == -1.0
    assert match("scroll down 3 pages").pages == 3.0
    assert match("scroll down 11 pages") is None


def test_another_page_needs_a_scroll_to_repeat_and_otherwise_goes_a_page_down() -> None:
    assert match("another page").pages == 1.0
    repeated = match("another page", last_scroll=(100.0, 0, 360), now=105.0)
    assert (repeated.kind, repeated.dy) == ("repeat", 360)


def test_again_only_repeats_inside_the_window_and_only_after_a_scroll() -> None:
    assert match("again") is None
    assert match("again", last_scroll=(100.0, 0, 360), now=105.0).kind == "repeat"
    assert match("again", last_scroll=(100.0, 0, 360), now=120.0) is None, "fifteen seconds is the window"
    assert match("again", last_scroll=(100.0, 0, 0), now=105.0) is None, "nothing scrolled"


def test_a_little_more_is_half_the_last_scroll() -> None:
    got = match("a little more", last_scroll=(100.0, 0, 400), now=101.0)
    assert (got.kind, got.scale) == ("repeat", 0.5)


# ------------------------------------------------------------------- what it types


def test_quoted_text_is_typed_as_written() -> None:
    assert match('type "hello there"').text == "hello there"
    assert match("type 'hello there'").text == "hello there"


def test_unquoted_text_that_reads_like_a_task_goes_to_the_model() -> None:
    assert match("type a reply to Anna") is None
    assert match("type the answer into the box") is None
    assert match("type hello").text == "hello"


def test_text_that_is_too_long_or_not_printable_is_refused() -> None:
    assert match("type " + "x" * 4000) is None
    assert match("type hi\u0000there") is None


# ------------------------------------------------------------------- what it clicks


def test_a_click_is_a_left_click_at_the_pointer() -> None:
    assert match("click").kind == "click"
    assert match("click here").kind == "click"
    assert match("double click").count == 2
    assert match("right click").button == "right"
    assert match("right-click").button == "right"


# --------------------------------------------------------------------- the planning


def test_a_scroll_lands_at_the_pointer_when_it_is_known() -> None:
    plan = inst().plan(match("scroll down"), 1280, 800, pointer=(100, 200))
    assert plan == ["scroll 100 200 0 360"]


def test_a_scroll_falls_back_to_the_centre_when_the_pointer_is_unknown_or_outside() -> None:
    assert inst().plan(match("scroll down"), 1280, 800) == ["scroll 640 400 0 360"]
    assert inst().plan(match("scroll down"), 1280, 800, pointer=(9999, 10)) == ["scroll 640 400 0 360"]


def test_a_page_scroll_becomes_pixels_of_the_frame_height() -> None:
    plan = inst().plan(match("page down"), 1280, 800)
    assert plan == ["scroll 640 400 0 680"], "85% of 800"


def test_a_repeat_at_half_scale_keeps_its_direction_and_at_least_one_line() -> None:
    got = match("a little more", last_scroll=(100.0, 0, 400), now=101.0)
    assert inst().plan(got, 1280, 800) == ["scroll 640 400 0 200"]
    small = match("a little more", last_scroll=(100.0, 0, 40), now=101.0)
    assert inst().plan(small, 1280, 800) == ["scroll 640 400 0 40"], "never below one 40 px line"


def test_typing_is_quoted_in_the_command_line() -> None:
    assert inst().plan(match('type "a b"'), 100, 100) == ['type "a b"']


def test_a_click_with_no_pointer_says_to_point_at_something() -> None:
    with pytest.raises(inst().InstantError, match="Point at what to click"):
        inst().plan(match("click"), 1280, 800)


def test_a_click_with_a_pointer_becomes_pixels() -> None:
    assert inst().plan(match("click"), 1280, 800, pointer=(10, 20)) == ["click 10 20"]
    assert inst().plan(match("right click"), 1280, 800, pointer=(10, 20)) == ["click 10 20 right"]
    assert inst().plan(match("double click"), 1280, 800, pointer=(10, 20)) == ["double 10 20"]


def test_a_frame_with_no_size_says_there_is_no_screen_yet() -> None:
    with pytest.raises(inst().InstantError, match="no screen frame yet"):
        inst().plan(match("scroll down"), 0, 800)


def test_an_open_that_breaks_the_link_rules_is_an_error_for_the_user() -> None:
    with pytest.raises(inst().InstantError):
        inst().plan(inst().Intent("open", text="file:///etc/passwd"), 100, 100)


# --------------------------------------------------------------- where the pointer is


class FakeFrame:
    def __init__(self, width: int, height: int, meta: dict[str, Any]) -> None:
        self.width = width
        self.height = height
        self.meta = meta


def test_a_cropped_frame_maps_the_pointer_through_its_region() -> None:
    frame = FakeFrame(1280, 800, {"region": [100.0, 50.0, 640.0, 400.0]})
    got = inst().pointer_in_frame(100.0 + 320.0, 50.0 + 200.0, frame, {})
    assert got == (640, 400), "the middle of the region is the middle of the frame"


def test_a_whole_display_frame_maps_through_the_display_it_names() -> None:
    frame = FakeFrame(1280, 800, {"display": 1})
    displays = {1: {"origin": [0, 0], "width_pt": 1280.0, "height_pt": 800.0}}
    assert inst().pointer_in_frame(640.0, 400.0, frame, displays) == (640, 400)


def test_a_pointer_outside_the_frame_or_on_an_unknown_display_is_none() -> None:
    frame = FakeFrame(1280, 800, {"region": [0.0, 0.0, 640.0, 400.0]})
    assert inst().pointer_in_frame(700.0, 100.0, frame, {}) is None
    assert inst().pointer_in_frame(10.0, 10.0, FakeFrame(10, 10, {"display": 9}), {}) is None


def test_a_nonsense_pointer_is_none_rather_than_a_crash() -> None:
    frame = FakeFrame(1280, 800, {"region": [0.0, 0.0, 640.0, 400.0]})
    assert inst().pointer_in_frame(float("nan"), 10.0, frame, {}) is None
    assert inst().pointer_in_frame("10", 10.0, frame, {}) is None


def test_a_frame_whose_region_has_no_area_is_none() -> None:
    frame = FakeFrame(1280, 800, {"region": [0.0, 0.0, 0.0, 400.0]})
    assert inst().pointer_in_frame(1.0, 1.0, frame, {}) is None


# ------------------------------------------------------------------ the whole thing


def test_a_multi_part_request_is_left_to_the_planner() -> None:
    assert match("open Notes and type hello") is None
    assert match("scroll down, then click") is None


def test_a_polite_prefix_is_stripped() -> None:
    assert match("please scroll down").kind == "scroll"
    assert match("scroll down please").kind == "scroll"
    assert match("can you scroll down").kind == "scroll"


def test_an_empty_or_multiline_request_is_nothing() -> None:
    assert match("") is None
    assert match("   ") is None
    assert match("scroll down\nand click") is None
    assert match(None) is None
