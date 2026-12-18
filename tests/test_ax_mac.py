"""The macOS AX reader, proved against a fake ApplicationServices.

A real AX tree needs a Mac with the Accessibility grant, which no runner has. What can
be proved anywhere is the part that would be wrong on every Mac if it were wrong here:
which attribute becomes which field, which roles become the vocabulary's roles, what a
secure field does, how a name is matched, and which object a session holds a cache
against.

The fake is the same shape pyobjc answers in - `(err, value)` from every copy, an
`AXValue` that only `AXValueGetValue` can unwrap, a list of action names - so a call
this file gets wrong is a call the real one would get wrong too. The calls themselves
(the real constructors, on a real Mac) are exercised by
`scripts/ci/macos_desktop_check.py`, which says plainly when the grant is missing.
"""

from __future__ import annotations

import copy
import sys
from typing import Any

import pytest

from drishti.act import ax
from drishti.structure import ax_mac


class Value:
    """An AXValue: opaque until `AXValueGetValue` is asked for the right type."""

    def __init__(self, kind: int, payload: Any) -> None:
        self.kind = kind
        self.payload = payload


class Point:
    def __init__(self, x: float, y: float) -> None:
        self.x, self.y = x, y


class Size:
    def __init__(self, width: float, height: float) -> None:
        self.width, self.height = width, height


class Element:
    """One AX element: attributes, and the actions it says it supports."""

    def __init__(self, role: str, **attributes: Any) -> None:
        self.attributes: dict[str, Any] = {"AXRole": role, **attributes}
        self.actions: list[str] = list(attributes.pop("actions", []))
        self.pressed: list[str] = []


class FakeApplicationServices:
    """The slice of ApplicationServices `act/ax.py` calls."""

    def __init__(self, app: Element, window: Element | None, focused: Element | None = None) -> None:
        self.app = app
        self.window = window
        self.focused = focused
        self.performed: list[tuple[Element, str]] = []

    def AXUIElementCreateSystemWide(self) -> str:
        return "system"

    def AXUIElementCopyAttributeValue(self, elem: Any, name: str, _out: object) -> tuple[int, Any]:
        if elem == "system":
            if name == ax.FOCUSED_APPLICATION:
                return 0, self.app
            if name == ax.FOCUSED_UI_ELEMENT:
                return 0, self.focused
            return -25205, None
        if not isinstance(elem, Element):
            return -25201, None
        if name == ax.FOCUSED_WINDOW:
            # pyobjc hands back a fresh wrapper for every copy, so the fake does too:
            # that is what makes the reader's memoisation the thing under test.
            return (0, copy.copy(self.window)) if self.window is not None else (-25204, None)
        if name in elem.attributes:
            return 0, elem.attributes[name]
        return -25205, None

    def AXUIElementCopyActionNames(self, elem: Element, _out: object) -> tuple[int, Any]:
        return 0, list(elem.actions)

    def AXValueGetValue(self, value: Value, kind: int, _out: object) -> tuple[bool, Any]:
        if value.kind != kind:
            return False, None
        return True, value.payload

    def AXUIElementPerformAction(self, elem: Element, action: str) -> int:
        if action not in elem.actions:
            return -25206
        elem.pressed.append(action)
        return 0

    def AXIsProcessTrusted(self) -> bool:
        return True


def _window() -> tuple[Element, Element, Element, Element]:
    """The window this file reads: a label, a button, a field and a secure field."""
    label = Element("AXStaticText", AXValue="Welcome")
    button = Element("AXButton", AXTitle="Save", AXEnabled=True, actions=["AXPress"])
    field = Element("AXTextField", AXTitle="Name", AXValue="typed so far", actions=["AXPress"])
    secure = Element("AXSecureTextField", AXTitle="Password", AXValue="hunter2")
    window = Element("AXWindow", AXTitle="probe", AXChildren=[label, button, field, secure])
    for child in (label, button, field, secure):
        child.attributes[ax.POSITION] = Value(ax.VALUE_POINT, Point(0, 0))
        child.attributes[ax.SIZE] = Value(ax.VALUE_SIZE, Size(80, 24))
    window.attributes[ax.POSITION] = Value(ax.VALUE_POINT, Point(10, 20))
    window.attributes[ax.SIZE] = Value(ax.VALUE_SIZE, Size(400, 300))
    return window, button, field, secure


@pytest.fixture()
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeApplicationServices:
    window, _button, field, _secure = _window()
    fake = FakeApplicationServices(Element("AXApplication"), window, focused=field)
    monkeypatch.setitem(sys.modules, "ApplicationServices", fake)  # type: ignore[arg-type]
    return fake


def test_the_tree_names_roles_boxes_and_actions(fake: FakeApplicationServices) -> None:
    tree = ax_mac.elements()
    by_name = {entry["name"]: entry for entry in tree if entry["name"]}
    assert by_name["Save"]["role"] == "button"
    assert by_name["Save"]["actions"] == ["click"]
    assert by_name["Name"]["role"] == "edit"
    assert by_name["Save"]["rect"] == [0, 0, 80, 24]
    assert by_name["Welcome"]["role"] == "text"
    assert tree[0]["role"] == "window"
    assert tree[0]["rect"] == [10, 20, 400, 300]


def test_a_secure_field_is_never_described(fake: FakeApplicationServices) -> None:
    """The value of a password field is the one thing on screen that must not travel."""
    names = [entry["name"] for entry in ax_mac.elements()]
    assert "Password" not in names
    assert "hunter2" not in str(ax_mac.elements())


def test_the_vocabulary_numbers_the_tree_the_way_windows_and_linux_do(fake: FakeApplicationServices) -> None:
    parsed = ax_mac.vocabulary()
    clickable = [element for element in parsed if "click" in element.supported()]
    assert any(element.name == "Save" for element in clickable)
    assert any("type" in element.supported() for element in parsed if element.role == "edit")


def test_a_name_is_pressed_through_ax_rather_than_at_its_pixels(fake: FakeApplicationServices) -> None:
    """AXPress is the control's own action: it reaches a control another window covers."""
    pressed, said = ax_mac.press_named("Save")
    assert pressed, said
    assert "Save" in said
    assert fake.window is not None
    button = fake.window.attributes[ax.CHILDREN][1]
    assert button.pressed == ["AXPress"]


def test_a_name_that_matches_nothing_is_refused_with_the_count(fake: FakeApplicationServices) -> None:
    pressed, said = ax_mac.press_named("Delete everything")
    assert pressed is False
    assert "no element on screen is named" in said
    assert "searched" in said


def test_the_read_back_is_the_focused_controls_value(fake: FakeApplicationServices) -> None:
    assert ax.focused_text() == "typed so far"


def test_a_secure_focused_field_is_not_read(fake: FakeApplicationServices) -> None:
    _window_elem, _button, _field, secure = _window()
    fake.focused = secure
    assert ax.focused_text() is None


def test_reading_fails_soft_when_there_is_no_ax(monkeypatch: pytest.MonkeyPatch) -> None:
    """A Linux or Windows box has no ApplicationServices, and that is not an exception."""
    monkeypatch.setitem(sys.modules, "ApplicationServices", None)
    assert ax.application_services() is None
    assert ax_mac.elements() == []
    assert ax.focused_text() is None
    assert ax.is_trusted() is False


def test_the_reader_hands_back_one_object_for_one_window(fake: FakeApplicationServices) -> None:
    """A session caches its element list against the object; a new object each read
    would mean a walk on every turn."""
    reader = ax_mac.AxReader()
    first = reader.window()
    second = reader.window()
    assert first is second
    assert fake.window is not None
    # The same window moved is a different key: the list read for the old box is not
    # reused for the new one.
    fake.window.attributes[ax.POSITION] = Value(ax.VALUE_POINT, Point(11, 20))
    assert reader.window() is not first


def test_the_reader_reads_elements_for_the_window_it_holds(fake: FakeApplicationServices) -> None:
    reader = ax_mac.AxReader()
    window = reader.window()
    elements = reader.read(window)
    assert any(element.name == "Save" for element in elements)


def test_the_dispatch_answers_darwin_with_the_ax_reader() -> None:
    from drishti.structure import reader as dispatch

    assert dispatch.reader_for("darwin") is not None
    assert dispatch.reader_for("freebsd") is None
    assert type(dispatch.make_reader("darwin")).__name__ == "AxReader"
