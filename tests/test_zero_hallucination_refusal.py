"""Named controls missing from the element tree must be refused in one line."""

from __future__ import annotations

from drishti.structure.elements import Element, Rect, refuse_missing_control


def _notepad() -> list[Element]:
    return [
        Element(eid="", role="document", name="Text editor", rect=Rect(166, 227, 686, 486)),
        Element(eid="", role="button", name="Headings", rect=Rect(373, 194, 57, 32)),
        Element(eid="", role="button", name="Close", rect=Rect(806, 154, 48, 30)),
    ]


def test_missing_save_button_refused_in_one_line() -> None:
    msg = refuse_missing_control("Save", _notepad())
    assert msg is not None
    assert "\n" not in msg
    assert "save" in msg.lower()
    assert "not" in msg.lower() or "no control" in msg.lower()


def test_present_control_is_not_refused() -> None:
    assert refuse_missing_control("Text editor", _notepad()) is None
    assert refuse_missing_control("headings", _notepad()) is None


def test_empty_target_refused_in_one_line() -> None:
    msg = refuse_missing_control("   ", _notepad())
    assert msg is not None and "\n" not in msg
