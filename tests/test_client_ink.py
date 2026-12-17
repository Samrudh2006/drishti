"""The client's drawing layer puts ink where the brain said, on the screen a person sees.

The brain writes its line in the frame it was shown. The screen is a different size, so
the arithmetic in `client.ink` is the difference between a box around the button and a
box around something else. A stroke in the wrong place is worse than no stroke: it says
something the brain did not say.
"""

from __future__ import annotations

import pytest

from drishti.client.ink import Ink, Refused, plan

FRAME = (1024, 768)
SCREEN = (0, 0, 1920, 1080)


def test_a_box_is_scaled_from_the_frame_to_the_screen() -> None:
    ink = plan('box 100 200 300 400 "the field"', frame=FRAME, screen=SCREEN)
    assert isinstance(ink, Ink), ink
    assert ink.verb == "box"
    # 1920/1024 = 1.875 horizontally, 1080/768 = 1.40625 vertically.
    assert ink.args["x"] == round(100 * 1.875)
    assert ink.args["y"] == round(200 * 1.40625)
    assert ink.args["w"] == round(300 * 1.875)
    assert ink.args["h"] == round(400 * 1.40625)


def test_a_circle_keeps_its_shape_on_a_screen_of_another_aspect() -> None:
    ink = plan("circle 512 384 100", frame=FRAME, screen=SCREEN)
    assert isinstance(ink, Ink), ink
    assert ink.args["r"] == round(100 * min(1.875, 1.40625)), "the radius was stretched into an ellipse"


def test_an_arrow_moves_both_of_its_points() -> None:
    ink = plan("arrow 0 0 1024 768", frame=FRAME, screen=SCREEN)
    assert isinstance(ink, Ink), ink
    assert (ink.args["x1"], ink.args["y1"]) == (0, 0)
    assert (ink.args["x2"], ink.args["y2"]) == (1920, 1080)


def test_a_second_monitor_to_the_left_is_a_negative_origin_not_a_wrong_picture() -> None:
    ink = plan("box 0 0 100 100", frame=FRAME, screen=(-1920, 0, 1920, 1080))
    assert isinstance(ink, Ink), ink
    assert ink.args["x"] == -1920


def test_a_pen_moves_by_deltas_so_they_scale_but_do_not_move() -> None:
    ink = plan("pen 100 100 10 10 10 -10", frame=FRAME, screen=SCREEN)
    assert isinstance(ink, Ink), ink
    assert (ink.args["x"], ink.args["y"]) == (round(100 * 1.875), round(100 * 1.40625))
    assert ink.args["moves"] == [[round(10 * 1.875), round(10 * 1.40625)], [round(10 * 1.875), round(-10 * 1.40625)]]


def test_prose_is_not_ink() -> None:
    assert plan("Label the field", frame=FRAME, screen=SCREEN) is None


def test_a_line_that_cannot_be_read_draws_nothing_and_says_why() -> None:
    said = plan("box 100", frame=FRAME, screen=SCREEN)
    assert isinstance(said, Refused), said
    assert said.reason


@pytest.mark.parametrize("line", ["box 0 0 10 10", "highlight 5 5 20 20", "underline 10 10 100 10", "step 1 50 50"])
def test_the_verbs_the_brain_sends_all_produce_ink(line: str) -> None:
    ink = plan(line, frame=FRAME, screen=SCREEN)
    assert isinstance(ink, Ink), f"{line!r} produced {ink}"
    assert ink.verb
