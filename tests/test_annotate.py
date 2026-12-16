"""Drawing on the overlay: shapes resolved from the tree, ink that stays out of our frames."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from drishti.annotate import (
    INK,
    MARIGOLD,
    Annotation,
    Painter,
    Shape,
    ink_pixels,
    render,
    resolve_element,
    shapes_for,
)
from drishti.structure.elements import Element, Rect


def element(eid: str, role: str, name: str, rect: Rect | None = None) -> Element:
    return Element(eid=eid, role=role, name=name, rect=rect)


SAVE = element("1", "button", "Save", Rect(800, 400, 100, 40))
CANCEL = element("2", "button", "Cancel", Rect(920, 400, 100, 40))
ERROR = element("3", "text", "Error: file not found", Rect(300, 200, 500, 30))
ELEMENTS = [SAVE, CANCEL, ERROR]


# -- resolving --------------------------------------------------------------


def test_a_named_button_is_found() -> None:
    assert resolve_element("the Save button", ELEMENTS) is SAVE


def test_a_named_error_line_is_found() -> None:
    assert resolve_element("circle the error", ELEMENTS) is ERROR


def test_the_longest_name_wins() -> None:
    save_as = element("4", "button", "Save as", Rect(0, 0, 10, 10))
    assert resolve_element("press Save", [SAVE, save_as]) is SAVE


def test_an_element_without_a_rectangle_is_never_a_target() -> None:
    """No rectangle means we do not know where it is, so we do not point."""
    assert resolve_element("the Save button", [element("1", "button", "Save")]) is None


def test_nothing_named_gives_nothing() -> None:
    assert resolve_element("the printer settings", ELEMENTS) is None


# -- shapes -----------------------------------------------------------------


def test_circle_the_save_button() -> None:
    annotation = shapes_for("circle the Save button", ELEMENTS)
    assert len(annotation.shapes) == 1
    shape = annotation.shapes[0]
    assert shape.kind == "circle"
    assert shape.rect is not None
    # It goes around the button, with a margin, not on top of it.
    assert shape.rect.x < SAVE.rect.x and shape.rect.y < SAVE.rect.y
    assert shape.rect.x + shape.rect.width > SAVE.rect.x + SAVE.rect.width


def test_point_at_retry_draws_an_arrow_that_ends_on_it() -> None:
    annotation = shapes_for("point at Cancel", ELEMENTS)
    shape = annotation.shapes[0]
    assert shape.kind == "arrow"
    assert shape.end is not None and shape.start is not None
    assert CANCEL.rect.x <= shape.end[0] <= CANCEL.rect.x + CANCEL.rect.width
    assert shape.start != shape.end


def test_two_clauses_give_two_shapes() -> None:
    annotation = shapes_for("circle the error and point at Save", ELEMENTS)
    assert [shape.kind for shape in annotation.shapes] == ["circle", "arrow"]


def test_a_label_uses_the_quoted_words() -> None:
    annotation = shapes_for('label Save "retry here"', ELEMENTS)
    shape = annotation.shapes[0]
    assert shape.kind == "label"
    assert shape.text == "retry here"


def test_an_unresolvable_clause_draws_nothing_instead_of_guessing() -> None:
    assert not shapes_for("circle the printer", ELEMENTS)


def test_an_empty_instruction_draws_nothing() -> None:
    assert not shapes_for("", ELEMENTS)


def test_a_tenglish_instruction_works() -> None:
    annotation = shapes_for("Save button ni circle chey", ELEMENTS)
    assert annotation.shapes and annotation.shapes[0].kind == "circle"


# -- ink --------------------------------------------------------------------


def test_the_ink_is_transparent_everywhere_else() -> None:
    image = render(shapes_for("circle the Save button", ELEMENTS), (1280, 800))
    assert image.size == (1280, 800)
    assert ink_pixels(image) > 0
    assert image.getpixel((10, 10))[3] == 0


def test_every_stroke_carries_a_dark_halo_so_it_reads_on_white() -> None:
    image = render(shapes_for("box the Save button", ELEMENTS), (1280, 800))
    colours = {colour for _, colour in image.getcolors(maxcolors=1 << 20) or []}
    assert any(colour[:3] == MARIGOLD[:3] for colour in colours)
    assert any(colour[:3] == INK[:3] for colour in colours)


def test_a_label_is_drawn_as_a_readable_block() -> None:
    image = render(shapes_for('label Save "fix this"', ELEMENTS), (1280, 800))
    assert ink_pixels(image) > 200


@pytest.mark.parametrize("kind", ["circle", "box", "arrow", "label", "underline"])
def test_every_shape_renders_without_error(kind: str) -> None:
    shape = Shape(kind, rect=Rect(10, 10, 100, 40), start=(0, 0), end=(50, 50), text="x")
    assert ink_pixels(render(Annotation([shape]), (200, 200))) > 0


def test_an_unknown_shape_is_refused() -> None:
    with pytest.raises(ValueError):
        Shape("scribble")


# -- showing and taking down ------------------------------------------------


def test_the_painter_shows_one_frame_and_can_take_it_down() -> None:
    shown: list[Image.Image] = []
    hidden: list[int] = []
    painter = Painter(shown.append, lambda: hidden.append(1), size=(1280, 800))
    painter.draw(shapes_for("circle the error", ELEMENTS))
    assert len(shown) == 1 and ink_pixels(shown[0]) > 0
    painter.clear()
    assert hidden == [1]
    assert painter.shown == []


def test_an_empty_annotation_clears_instead_of_showing_a_blank_frame() -> None:
    shown: list[Image.Image] = []
    hidden: list[int] = []
    painter = Painter(shown.append, lambda: hidden.append(1), size=(640, 480))
    painter.draw(shapes_for("circle the printer", ELEMENTS))
    assert shown == []
    assert hidden == [1]


def test_the_words_and_the_ink_go_together() -> None:
    painter = Painter(lambda image: None, lambda: None, size=(640, 480))
    painter.explain_with(["This is a missing file.", "Next: check the path."],
                         shapes_for("circle the error", ELEMENTS))
    assert painter.words[0].startswith("This is")
    assert len(painter.shown) == 1


def test_the_mark_is_never_drawn_into_the_annotation_ink() -> None:
    """The brand belongs to the pill, not to the ink over the screen.

    An annotation is about the thing being explained; a logo in the middle of it
    would be noise at the moment the user is reading the screen.
    """
    import drishti.annotate as annotate

    source = Path(annotate.__file__).read_text(encoding="utf-8")
    assert "from .pill" not in source and "import pill" not in source
    assert "MARK" not in source
    image = render(shapes_for("circle the error", ELEMENTS), (900, 400))
    # Ink only where a shape is: the top-left corner stays transparent.
    assert image.getpixel((2, 2))[3] == 0
