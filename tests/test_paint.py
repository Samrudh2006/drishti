"""What to draw in a paint app, and where: the decisions, pinned.

The proof that a figure reaches a real canvas is `scripts/ci/paint_donkey.py` on a
real desktop, and a test is not that. What a test can hold is the arithmetic a
person cannot check by eye: that a figure stays inside the canvas it was given,
that it keeps its shape, that it stays inside the stroke budget the action cap
allows, that the page is found in the picture rather than assumed, and that the
check on the pixels says no when nothing was drawn - the last one because a check
that cannot fail is not a check.
"""

from __future__ import annotations


import pytest
from PIL import Image, ImageDraw

from drishti import paint
from drishti.engine.commands import Command, parse_line


def page_of(image: Image.Image) -> paint.Rect:
    """The page in a capture, or a failure: every test below draws on a real page."""
    rect = paint.canvas(image)
    assert rect is not None, "no page found in the capture"
    return rect


def blank(size: tuple[int, int] = (900, 700), colour: str = "white") -> Image.Image:
    return Image.new("RGB", size, colour)


def window(page: tuple[int, int] = (600, 400), size: tuple[int, int] = (800, 600)) -> Image.Image:
    """A screen with one flat page on it, and chrome around it."""
    image = blank(size, (90, 100, 112))
    ImageDraw.Draw(image).rectangle((20, 60, 19 + page[0], 59 + page[1]), fill="white")
    return image


def drawn(image: Image.Image, drawing: paint.Drawing, colour: str = "black") -> Image.Image:
    """The same capture with the drawing's strokes on it, which is what a paint app leaves."""
    after = image.copy()
    draw = ImageDraw.Draw(after)
    for stroke in drawing.strokes:
        draw.line([(x, y) for x, y in stroke], fill=colour, width=3)
    return after


# ------------------------------------------------------------------ the figures


@pytest.mark.parametrize("figure", paint.FIGURES, ids=[f.name for f in paint.FIGURES])
def test_every_figure_is_drawable_inside_the_budget(figure: paint.Figure) -> None:
    """A figure that needed more strokes than a minute allows would be cut off part-way."""
    drawing = paint.plan(figure, paint.Rect(0, 0, 600, 600))
    assert drawing.segments <= paint.MAX_STROKES
    assert drawing.segments == len(drawing.commands())


@pytest.mark.parametrize("figure", paint.FIGURES, ids=[f.name for f in paint.FIGURES])
def test_a_figure_keeps_its_shape_on_any_canvas(figure: paint.Figure) -> None:
    """Aspect is kept: a donkey stretched to fill a wide canvas is not the same animal."""
    x0, y0, x1, y1 = figure.box()
    wanted = (x1 - x0) / (y1 - y0)
    for rect in (paint.Rect(0, 0, 600, 300), paint.Rect(0, 0, 300, 600), paint.Rect(50, 40, 800, 500)):
        got = paint.plan(figure, rect).box()
        assert got.w / got.h == pytest.approx(wanted, rel=0.03)


def test_a_figure_lands_inside_the_canvas_and_clear_of_its_edges() -> None:
    rect = paint.Rect(100, 100, 500, 400)
    drawing = paint.plan(paint.DONKEY, rect)
    for stroke in drawing.strokes:
        for x, y in stroke:
            assert rect.x <= x <= rect.right
            assert rect.y <= y <= rect.bottom
    box = drawing.box()
    assert box.x > rect.x and box.y > rect.y
    assert box.right < rect.right and box.bottom < rect.bottom


def test_a_small_canvas_is_drawn_inside_it_and_inside_the_budget() -> None:
    rect = paint.Rect(0, 0, paint.MIN_CANVAS, paint.MIN_CANVAS)
    drawing = paint.plan(paint.DONKEY, rect)
    assert drawing.segments <= paint.MAX_STROKES
    for stroke in drawing.strokes:
        for x, y in stroke:
            assert rect.x <= x <= rect.right
            assert rect.y <= y <= rect.bottom


def test_a_canvas_with_no_room_is_refused() -> None:
    with pytest.raises(ValueError):
        paint.plan(paint.DONKEY, paint.Rect(0, 0, 0, 0))


# ------------------------------------------------------------------- his words


@pytest.mark.parametrize(
    "said",
    [
        "paint open chesi oka donkey image veyyi",
        "open paint and draw a donkey",
        "draw a donkey in paint",
        "oka gaadidha veyyi",
        "గాడిద వేయి",
    ],
)
def test_the_sentence_he_actually_says_is_a_donkey(said: str) -> None:
    request = paint.request(said)
    assert request is not None
    assert request.subject.name == "donkey"
    assert request.app == "mspaint"


def test_a_subject_being_talked_about_is_not_a_request_to_draw_it() -> None:
    """No drawing verb and no paint app: this is a sentence about a donkey, not a task."""
    assert paint.request("the donkey in that photo is small") is None
    assert paint.request("open paint") is None


def test_a_word_that_contains_a_subject_is_not_that_subject() -> None:
    assert paint.subject("a glass of water") is None
    assert paint.subject("the painting on the wall") is None


def test_each_figure_answers_to_its_own_name() -> None:
    assert paint.subject("draw a cat") == paint.CAT
    assert paint.subject("draw a house") == paint.HOUSE
    assert paint.subject("draw a star") == paint.STAR
    assert paint.subject("draw a dragon") is None


# ---------------------------------------------------------------- finding the page


def test_the_page_is_the_flat_region_not_the_chrome() -> None:
    found = paint.canvas(window())
    assert found is not None
    assert (found.x, found.y) == (20, 60)
    assert (found.w, found.h) == (600, 400)


def test_a_dark_page_is_a_page_too() -> None:
    image = blank((800, 600), (90, 100, 112))
    ImageDraw.Draw(image).rectangle((20, 60, 619, 459), fill="black")
    found = paint.canvas(image)
    assert found is not None
    assert (found.w, found.h) == (600, 400)


def test_a_picture_with_no_flat_region_in_it_says_so() -> None:
    """No page, no answer: a checkerboard is not a canvas to draw on."""
    image = blank((800, 600), (90, 100, 112))
    draw = ImageDraw.Draw(image)
    for y in range(0, 600, 20):
        for x in range(0, 800, 20):
            if (x // 20 + y // 20) % 2:
                draw.rectangle((x, y, x + 19, y + 19), fill="white")
    assert paint.canvas(image) is None


def test_a_thumbnail_is_not_a_page() -> None:
    assert paint.canvas(blank((paint.MIN_CANVAS - 10, paint.MIN_CANVAS - 10))) is None


# ------------------------------------------------------------------ the check


def test_the_check_passes_on_the_figure_the_plan_said() -> None:
    before = window()
    drawing = paint.plan(paint.DONKEY, page_of(before))
    report = paint.verify(before, drawn(before, drawing), drawing)
    assert report.ok, report.reason
    assert report.drawn == report.segments
    assert report.missing == ()


def test_the_check_refuses_a_screen_that_did_not_change() -> None:
    """The check has to be able to fail, or a green run means nothing."""
    before = window()
    drawing = paint.plan(paint.DONKEY, page_of(before))
    report = paint.verify(before, before, drawing)
    assert not report.ok
    assert "no ink" in report.reason


def test_the_check_refuses_a_scribble_somewhere_else() -> None:
    before = window()
    drawing = paint.plan(paint.DONKEY, page_of(before))
    after = before.copy()
    ImageDraw.Draw(after).line((30, 70, 120, 100), fill="black", width=3)
    report = paint.verify(before, after, drawing)
    assert not report.ok


def test_the_check_refuses_half_a_figure() -> None:
    before = window()
    drawing = paint.plan(paint.DONKEY, page_of(before))
    half = paint.Drawing(
        subject=drawing.subject,
        canvas=drawing.canvas,
        strokes=drawing.strokes[: len(drawing.strokes) // 2],
    )
    after = drawn(before, drawing)
    report = paint.verify(before, after, drawing)
    assert report.ok
    cut = paint.verify(before, drawn(before, half), drawing)
    assert not cut.ok
    assert "no ink" in cut.reason


def test_light_ink_on_a_dark_page_is_ink() -> None:
    image = blank((800, 600), (90, 100, 112))
    ImageDraw.Draw(image).rectangle((20, 60, 619, 459), fill="black")
    before = image
    rect = paint.canvas(before)
    assert rect is not None
    drawing = paint.plan(paint.DONKEY, rect)
    report = paint.verify(before, drawn(before, drawing, "white"), drawing)
    assert report.ok, report.reason


def test_the_check_passes_on_pages_of_different_sizes() -> None:
    """The plan is made on the page that was found, so the page's size cannot decide the verdict.

    Two runs of the same script on the same 1920x1080 runner opened the paint app at two
    window sizes, and the page came up 1152x648 in one and 1520x709 in the other. A check
    whose verdict moves with the window is a check that goes red on a green product.
    """
    for page in ((600, 400), (1152, 648), (480, 620)):
        before = window(page=page, size=(page[0] + 200, page[1] + 200))
        drawing = paint.plan(paint.DONKEY, page_of(before))
        report = paint.verify(before, drawn(before, drawing), drawing)
        assert report.ok, f"{page}: {report.reason}"


def test_ink_the_figure_did_not_ask_for_does_not_move_the_verdict() -> None:
    """The red run: every stroke had ink, and one changed line at the page's edge failed it.

    On 20 December the ink box was taken over every changed pixel on the page, so a tool
    highlight or a repainted border stretched it from the figure to the page's corners and
    a drawing that had landed exactly where it was planned was reported as away from it.
    """
    before = window(page=(1152, 648), size=(1352, 848))
    drawing = paint.plan(paint.DONKEY, page_of(before))
    after = drawn(before, drawing)
    page = page_of(before)
    edge = ImageDraw.Draw(after)
    edge.line((page.x, page.y, page.right - 1, page.y), fill="black", width=1)
    edge.line((page.x, page.bottom - 1, page.right - 1, page.bottom - 1), fill="black", width=1)
    report = paint.verify(before, after, drawing)
    assert report.ok, report.reason
    assert report.stray > 0, "the ink outside the figure was not counted, so a reader cannot see it"


def test_a_capture_that_does_not_contain_the_canvas_is_not_a_pass() -> None:
    before = window()
    drawing = paint.plan(paint.DONKEY, paint.Rect(2000, 2000, 400, 400))
    report = paint.verify(before, before, drawing)
    assert not report.ok


# ----------------------------------------------------------------- the lines


def test_the_lines_are_drags_the_grammar_accepts() -> None:
    """The client, the gate and the sink know `drag`; nothing new reaches the wire."""
    drawing = paint.plan(paint.DONKEY, paint.Rect(0, 0, 800, 600))
    lines = drawing.commands()
    assert len(lines) == drawing.segments
    for line in lines:
        parsed = parse_line(line, width=800, height=600)
        assert isinstance(parsed, Command), line
        assert parsed.verb == "drag"
        x1, y1, x2, y2 = (parsed.args[k] for k in ("x1", "y1", "x2", "y2"))
        assert 0 <= x1 <= 800 and 0 <= x2 <= 800
        assert 0 <= y1 <= 600 and 0 <= y2 <= 600


def test_the_drawing_says_what_it_is_in_one_line() -> None:
    drawing = paint.plan(paint.DONKEY, paint.Rect(0, 0, 800, 600))
    said = paint.describe(drawing)
    assert said.startswith("a donkey")
    assert str(drawing.segments) in said


def test_a_figure_over_the_budget_is_simplified_rather_than_refused() -> None:
    """A canvas too small for the whole outline still gets an animal, and says so."""
    drawing = paint.plan(paint.DONKEY, paint.Rect(0, 0, 800, 600), budget=12)
    assert drawing.simplified
    assert drawing.segments <= paint.MAX_STROKES
    assert len(drawing.commands()) == drawing.segments


def test_a_figure_gives_up_its_details_before_its_shape() -> None:
    """A whisker goes before a leg: losing an eye leaves a cat, losing a leg does not."""
    drawing = paint.plan(paint.CAT, paint.Rect(0, 0, 800, 600), budget=paint.CAT.strokes - 2)
    assert drawing.dropped == 2
    assert not drawing.simplified
    assert drawing.segments <= paint.CAT.strokes - 2
