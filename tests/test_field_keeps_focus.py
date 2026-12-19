"""A field that already has the caret is not clicked into again.

The Windows actor puts the caret in the window before typing by clicking the middle
of it. That is right for the first line and wrong for the second: the click dismisses
whatever the field was showing - an address or search suggestion list - and the rest
of the line goes to the control the click landed on. The field below models that, so
the decision can be shown rather than argued: with the verified field still focused
the click is skipped and the text lands, and with the field unknown the click happens
and the text does not.
"""

from __future__ import annotations

from typing import Any

import pytest

from drishti.actor import DesktopActor
from drishti.engine import focusfield

FIELD = 0x1234


class Field:
    """A control that keeps what is typed while it has the caret.

    A click anywhere in the window dismisses its suggestion list and drops the caret,
    which is what a real autocomplete field does when it is clicked again.
    """

    def __init__(self) -> None:
        self.text = ""
        self.caret = True
        self.list_open = True
        self.lost = ""

    def click(self) -> None:
        self.caret = False
        self.list_open = False

    def type(self, piece: str) -> None:
        if self.caret:
            self.text += piece
        else:
            self.lost += piece


class User32:
    def __init__(self, field: Field, foreground: int = 1) -> None:
        self.field = field
        self.foreground = foreground
        self.sends = 0

    def GetForegroundWindow(self) -> int:
        return self.foreground

    def SendInput(self, count: int, array: Any, size: int) -> int:
        # Two records per character, in the order the actor built them.
        for index in range(0, count, 2):
            self.field.type(chr(array[index].u.ki.wScan))
        self.sends += 1
        return count


@pytest.fixture
def build(monkeypatch: pytest.MonkeyPatch):
    def make(*, focused: int | None = FIELD, foreground: int = 1) -> tuple[DesktopActor, Field, User32]:
        field = Field()
        one = DesktopActor(platform="win32")
        one.window = 1
        one.title = "Test Window"
        user32 = User32(field, foreground)
        one._user32 = lambda: user32  # type: ignore[method-assign]
        one._focus = lambda hwnd: None  # type: ignore[method-assign]
        one._click_inside = lambda hwnd: field.click()  # type: ignore[method-assign]
        one._wait_until_shown = lambda text, seconds=0.3: None  # type: ignore[method-assign]
        one._read_back = lambda text: field.text  # type: ignore[method-assign]
        # raising=False so this file runs against a tree without the change and the
        # assertions below are what fail, rather than the fixture.
        monkeypatch.setattr(focusfield, "focused_control", lambda: focused, raising=False)
        return one, field, user32

    return make


def test_a_verified_field_keeps_the_caret_across_a_plain_type(build) -> None:
    one, field, user32 = build()
    one.field = FIELD  # a confirmed write landed here
    assert one.field_keeps_focus() is True
    assert one._type("suggest me") == len("suggest me")
    assert user32.sends >= 1
    assert field.text == "suggest me", "the text did not land in the field"
    assert field.list_open is True, "the click dismissed the suggestion list"


def test_with_the_field_unknown_the_click_happens_and_the_text_is_lost(build) -> None:
    """Putting the click back: the same field, the same line, nothing lands."""
    one, field, _user32 = build()
    one.field = 0  # nothing verified yet
    assert one.field_keeps_focus() is False
    one._type("suggest me")
    assert field.list_open is False, "the click has to happen for this to be the old behaviour"
    assert field.text == ""
    assert field.lost == "suggest me"


def test_a_field_that_lost_the_caret_is_clicked_into_again(build) -> None:
    one, field, _user32 = build(focused=0x9999)
    one.field = FIELD
    assert one.field_keeps_focus() is False, "the caret is somewhere else now"
    one._type("second line")
    assert field.list_open is False


def test_another_window_in_front_is_clicked_into(build) -> None:
    one, _field, _user32 = build(foreground=2)
    one.field = FIELD
    assert one.field_keeps_focus() is False, "a window in front is not the field we know"


def test_a_verified_write_records_the_field_it_landed_in(build) -> None:
    one, _field, _user32 = build()
    one._type("first line", preserve_focus=True)
    assert one.field == FIELD


def test_the_click_clears_the_field_it_no_longer_knows(build) -> None:
    one, _field, _user32 = build(focused=0x9999)
    one.field = FIELD
    one._type("line")
    assert one.field == 0, "the click put the caret somewhere, and that is not the old field"


def test_a_plain_type_after_a_verified_write_keeps_the_suggestion_list(build) -> None:
    """The order it happens in: a confirmed write into the field, then the next line."""
    one, field, _user32 = build()
    one._type("first line", preserve_focus=True)
    assert field.text == "first line"
    assert field.list_open is True
    one._type("suggest me")
    assert field.list_open is True, "the plain type clicked inside and dismissed the list"
    assert field.text == "first linesuggest me"
