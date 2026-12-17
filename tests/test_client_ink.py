"""The client's drawing layer puts ink where the brain said, on the screen a person sees.

The brain writes its line in the frame it was shown. The screen is a different size, so
the arithmetic in `client.ink` is the difference between a box around the button and a
box around something else. A stroke in the wrong place is worse than no stroke: it says
something the brain did not say.
"""

from __future__ import annotations

from typing import Any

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


# --- the picture -----------------------------------------------------------


def pixels(line: str, size: tuple[int, int] = (400, 300)) -> Any:
    from drishti.client.ink import Ink, plan, render

    ink = plan(line, frame=size, screen=(0, 0, size[0], size[1]))
    assert isinstance(ink, Ink), ink
    return render(ink, size)


def test_a_box_puts_ink_on_its_edges_and_none_in_the_middle() -> None:
    """Sampled at the middle of each edge: the corners are rounded, so the exact corner
    pixel is outside the path and would measure the radius rather than the box."""
    image = pixels("box 50 50 100 60")
    for point, side in (((50, 80), "left"), ((150, 80), "right"), ((100, 50), "top"), ((100, 110), "bottom")):
        assert image.getpixel(point)[3] > 0, f"no ink on the box's {side} edge"
    assert image.getpixel((100, 80))[3] == 0, "the inside of the box was filled"


def test_a_highlight_fills_and_a_box_does_not() -> None:
    image = pixels("highlight 50 50 100 60")
    assert image.getpixel((100, 80))[3] > 0, "the highlight did not fill"


def test_an_arrow_ends_where_the_line_ends() -> None:
    image = pixels("arrow 40 40 300 200")
    assert image.getpixel((40, 40))[3] > 0, "the arrow's tail has no ink"
    near_end = any(image.getpixel((300 - dx, 200 - dy))[3] > 0 for dx in range(0, 14) for dy in range(0, 14))
    assert near_end, "nothing was drawn at the arrow's head"


def test_a_label_carries_the_words_and_nothing_else_does() -> None:
    image = pixels('label 60 60 "the field"')
    box = image.getbbox()
    assert box is not None and box[0] >= 40 and box[1] >= 40, box


def test_ink_is_transparent_where_nothing_was_drawn() -> None:
    image = pixels("circle 200 150 40")
    assert image.getpixel((5, 5))[3] == 0


def test_a_draw_line_is_no_longer_refused_by_the_dispatcher() -> None:
    """The refusal that made Guide invisible: Dispatcher had no drawing layer.

    This asserts the wiring, not the pixels: the dispatcher carries a draw line to the
    ink layer instead of answering DRAW_PAUSED, and the layer says what it drew.
    """
    from drishti.client.dispatch import Dispatcher
    from drishti.client.paint import Ink

    class FakeWindow:
        _hwnd = 1

        def desktop(self) -> tuple[int, int, int, int]:
            return (0, 0, 400, 300)

        def show(self, image: Any) -> None:
            self.shown = image

        def clear(self) -> None:
            self.cleared = True

    window = FakeWindow()
    dispatcher = Dispatcher(mode="background", drawings=Ink(window))  # type: ignore[arg-type]

    outcome = asyncio_run(dispatcher.run({"line": 'box 10 10 50 40 "here"'}))
    assert outcome.ok, outcome
    assert outcome.observed.get("drawn") == "box", outcome.observed
    assert window.shown.size == (400, 300)


def asyncio_run(coro: Any) -> Any:
    import asyncio

    return asyncio.run(coro)
