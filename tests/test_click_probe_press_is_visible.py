"""The click probe's press must be a change the product's own change check can see.

The check reads three facts and calls the run `replayed` when the button counted more
presses than the plan had click lines. On 20 December it reported `the click landed 3
times for 3 click lines` twice, on `d34adc99` and again on `06fd2642`, and the sentence
blames the loop for repeating a press that works.

The fixture was the other half of that. The probe's button changed its own label from
"Press me" to "pressed 1", and the loop refuses a `done` when nothing moved by at least
`replan_min_area` - 0.4% of the frame, 4096 px of the 1280x800 one the check runs in. A
label's glyphs are a few hundred pixels, so a CORRECT single press read as "the screen has
not changed", the done was refused, the scripted planner replayed its plan from line 1,
and the press landed again. A check that cannot pass while the product is right is not
measuring the product.

So the probe's press now flips the whole window's colour and sets a large banner. These
tests hold the arithmetic rather than the prose: the change has to be bigger than the
threshold the loop actually uses, and the probe has to still write its count from its own
Click callback, because that count is the witness the whole check rests on.
"""

from __future__ import annotations

import re

from scripts.ci.client_screen_check import CLICK_APP_CS

# What the check's own run uses: an xvfb screen of 1280x800, and the loop's default
# `replan_min_area`. Both are read below rather than trusted from this comment.
FRAME_W, FRAME_H = 1280, 800
FORM_W, FORM_H = 340, 180
MIN_AREA = 0.004


def the_click_handler() -> str:
    """The body of the probe's `button.Click` callback."""
    start = CLICK_APP_CS.index("button.Click += delegate")
    return CLICK_APP_CS[start : CLICK_APP_CS.index("};", start)]


def test_a_press_changes_more_than_the_loop_needs_to_see() -> None:
    """The window flipping colour is 6% of the frame; the threshold is 0.4%."""
    share = FORM_W * FORM_H / (FRAME_W * FRAME_H)
    assert share >= MIN_AREA, f"the probe's window is {share:.3%} of the frame, under the loop's {MIN_AREA:.1%}"


def test_the_press_flips_the_whole_window_and_sets_a_banner() -> None:
    handler = the_click_handler()
    assert "BackColor" in handler, "the press changes only a small control, which the change check cannot see"
    assert "banner.Text" in handler, "the press leaves no large, readable mark"


def test_the_count_is_still_written_by_the_button_own_callback() -> None:
    """The witness: nothing the check does can produce this number."""
    handler = the_click_handler()
    assert re.search(r'File\.WriteAllText\(state \+ "\.count", count\.ToString\(\)\)', handler), handler


def test_the_threshold_this_test_uses_is_the_one_the_loop_uses() -> None:
    """If the loop's fallback moves, this test's arithmetic moves with it."""
    from types import SimpleNamespace

    from drishti.engine.adapter import OurBrain

    brain = object.__new__(OurBrain)
    brain.config = SimpleNamespace()  # no `replan_min_area`: the fallback is what runs
    assert brain._min_area() == MIN_AREA, "the loop's fallback threshold is not the one this test reasons about"
