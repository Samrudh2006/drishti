"""Where the picture reader sits: when a picture is read, and what the table says about it.

`structure/ocr.py` reads a frame. This is the seat around it: the tree answers first,
the picture answers only when the tree cannot, the table says which readers answered,
and the rows a picture produced go through the same gate, the same ladder and the same
wire as the rows a tree produced.

What the rows do once they exist - the wire, the ladder, the gate - is
`tests/test_ocr_row_in_the_product.py`.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from drishti.structure import ocr, ocr_read
from drishti.structure.elements import Element, Rect


def element(
    name: str,
    *,
    role: str = "text",
    eid: str = "ocr:r1",
    rect: tuple[int, int, int, int] = (100, 100, 60, 20),
    actions: frozenset[str] = frozenset({"click"}),
) -> Element:
    return Element(eid=eid, role=role, name=name, rect=Rect(*rect), actions=actions)


def tree_button(name: str = "Save", rect: tuple[int, int, int, int] = (100, 100, 80, 30)) -> Element:
    return Element(eid="atspi:/org/a11y/atspi/accessible/7", role="button", name=name, rect=Rect(*rect))


def tree_pane(name: str = "Document") -> Element:
    return Element(eid="atspi:/org/a11y/atspi/accessible/2", role="pane", name=name, rect=Rect(0, 0, 900, 700))


class Reader:
    """A tree reader: answers `read()` and nothing else, the way a real one does."""

    def __init__(self, rows: list[Element]) -> None:
        self.rows = rows
        self.reads = 0

    def read(self) -> list[Element]:
        self.reads += 1
        return list(self.rows)


def frame(picture: bytes = b"jpeg-bytes") -> Any:
    return SimpleNamespace(jpeg=picture, width=640, height=360, meta={"display": 1})


# -- when the picture is read -------------------------------------------------


def test_a_window_that_publishes_nothing_needs_the_picture() -> None:
    assert ocr_read.needs_ocr([]) is True


def test_a_window_of_panes_and_labels_needs_the_picture() -> None:
    """A self-drawn UI reports structure and no controls, which is a canvas with a tree."""
    assert ocr_read.needs_ocr([tree_pane("Document")]) is True


def test_a_window_with_a_control_does_not() -> None:
    assert ocr_read.needs_ocr([tree_pane(), tree_button()]) is False


def test_a_name_the_tree_does_not_carry_needs_the_picture() -> None:
    assert ocr_read.needs_ocr([tree_button("Save")], asked="Export") is True


def test_a_name_the_tree_carries_does_not() -> None:
    assert ocr_read.needs_ocr([tree_button("Save changes")], asked="save") is False


# -- merging a picture into a tree -------------------------------------------


def test_a_word_inside_a_named_control_is_the_controls_label_not_a_second_row() -> None:
    """One Save button must not become a two-row question because its label was read."""
    merged = ocr_read.merge([tree_button("Save", rect=(100, 100, 80, 30))], [element("Save", rect=(110, 105, 40, 14))])

    assert [row.role for row in merged] == ["button"]


def test_a_word_inside_a_pane_is_kept_because_the_tree_says_nothing_there() -> None:
    """A PDF an app renders itself lives inside a pane; the picture is the only reader."""
    merged = ocr_read.merge([tree_pane()], [element("Total 4,210", rect=(100, 100, 120, 16))])

    assert [row.name for row in merged] == ["Document", "Total 4,210"]


def test_the_trees_own_rows_keep_their_order_and_their_numbers() -> None:
    """`press #2` written against yesterday's table has to mean the same control today."""
    tree = [tree_button("Open", rect=(10, 10, 40, 20)), tree_button("Close", rect=(60, 10, 40, 20))]

    merged = ocr_read.merge(tree, [element("Cancel", rect=(400, 400, 40, 20))])

    assert [row.name for row in merged] == ["Open", "Close", "Cancel"]


# -- the read, and what it says about itself ----------------------------------


def test_a_read_that_does_not_need_the_picture_does_not_read_it(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: Any, **kwargs: Any) -> list[Element]:
        raise AssertionError("the picture was read for a screen whose tree answered")

    monkeypatch.setattr(ocr, "read_frame", refuse)

    read = ocr_read.read_screen(Reader([tree_button()]), frame(), platform="win32")

    assert read.source == "uia"
    assert read.line() == "read by uia: 1 from the tree"


def test_a_read_of_a_silent_tree_names_both_readers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ocr, "read_frame", lambda *a, **k: [element("Export")])

    read = ocr_read.read_screen(Reader([]), frame(), platform="win32")

    assert read.source == "ocr"
    assert [row.name for row in read.elements] == ["Export"]
    assert "0 from the tree, 1 from the picture" in read.line()


def test_a_tree_and_a_picture_together_say_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ocr, "read_frame", lambda *a, **k: [element("Total 4,210", rect=(300, 300, 90, 16))])

    read = ocr_read.read_screen(Reader([tree_pane()]), frame(), platform="linux")

    assert read.source == "atspi+ocr"
    assert [row.name for row in read.elements] == ["Document", "Total 4,210"]


def test_a_reader_that_is_not_installed_is_a_sentence_and_the_tree_still_answers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing(*args: Any, **kwargs: Any) -> list[Element]:
        raise ocr.OcrUnavailable("install it with: winget install --id UB-Mannheim.TesseractOCR")

    monkeypatch.setattr(ocr, "read_frame", missing)

    read = ocr_read.read_screen(Reader([]), frame(), platform="win32")

    assert read.elements == []
    assert read.source == "uia"
    assert "winget" in read.note


def test_no_frame_yet_is_not_a_blank_screen(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: Any, **kwargs: Any) -> list[Element]:
        raise AssertionError("the picture was read with no frame")

    monkeypatch.setattr(ocr, "read_frame", refuse)

    read = ocr_read.read_screen(Reader([]), frame(picture=b""), platform="win32")

    assert read.elements == []
    # An empty table is not a blank screen. The note says the walk ran and found no
    # controls, which is what happened here; what the test refuses is a picture being
    # read with no frame, which the refusing reader above would have raised.
    assert read.note.startswith("The element table is empty")
    assert "could not read it" in read.note
