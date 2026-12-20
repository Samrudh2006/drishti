"""How many children of a node the walks visit, and whether a fifth can be invisible.

The claim from the action-verbs lane was that the accessibility reader walks only the first
four children of each node, so a control that is the fifth child of a window cannot be seen.
Two different things can produce that symptom and they need different answers: a width limit
(children per node) and a depth limit (levels). This file answers the width half with the
walk's own code, and pins the one width limit the tree actually has - the Linux walker's
children-per-node ceiling, which was 12 and is now 64.

What a fake cannot prove: that a real window's fifth child is read. That is
`tests/test_element_helper_windows.py`, which now puts the named control sixth in a real
WinForms window.
"""

from __future__ import annotations

from typing import Any

import pytest

from drishti.structure import atspi_linux
from drishti.structure.uia_win import MAX_DEPTH, MAX_ELEMENTS, UiaReader


class Rect:
    def __init__(self, left: int, top: int, right: int, bottom: int) -> None:
        self.left, self.top, self.right, self.bottom = left, top, right, bottom


class Control:
    def __init__(self, name: str, children: tuple[Any, ...] = ()) -> None:
        self.Name = name
        self.ControlTypeName = "ButtonControl"
        self.AutomationId = ""
        self.IsEnabled = True
        self.IsOffscreen = False
        self.BoundingRectangle = Rect(0, 0, 40, 20)
        self._children = list(children)

    def GetChildren(self) -> list[Any]:
        return list(self._children)

    def GetValuePattern(self) -> Any:
        raise RuntimeError("no value pattern")


def test_the_windows_walk_visits_every_child_not_the_first_four() -> None:
    """No width limit in the walk: eight children, eight rows, the eighth included."""
    children = tuple(Control(f"button {index}") for index in range(1, 9))
    found = UiaReader(cache=False).read(Control("window", children))
    names = [element.name for element in found]
    assert names == ["window"] + [f"button {index}" for index in range(1, 9)], names


def test_the_windows_walks_only_limits_are_depth_and_total() -> None:
    """The two caps that exist, named: levels and total elements. Neither is four."""
    assert MAX_DEPTH == 16 and MAX_ELEMENTS == 400
    # A chain deeper than the depth cap stops at the cap and says how many it skipped.
    root = Control("level 0")
    node = root
    for level in range(1, MAX_DEPTH + 4):
        child = Control(f"level {level}")
        node._children = [child]
        node = child
    reader = UiaReader(cache=False)
    found = reader.read(root)
    assert len(found) == MAX_DEPTH + 1, [element.name for element in found]
    assert reader.skipped >= 1, "the walk dropped nodes past the depth cap without counting them"


def test_the_linux_walk_is_not_stopped_at_twelve_children(monkeypatch: pytest.MonkeyPatch) -> None:
    """The one width limit in the tree, and that it now holds a row longer than twelve.

    A row of twenty controls is ordinary - a toolbar, a table's first row - and the ceiling
    was 12, so the thirteenth was invisible while the table read as complete.
    """
    assert atspi_linux.MAX_CHILDREN >= 20, atspi_linux.MAX_CHILDREN

    children = {f"/child/{index}": (f":1.{index}", f"/child/{index}") for index in range(20)}

    def fake_child(address: str, dest: str, path: str, index: int) -> tuple[str, str] | None:
        return children.get(f"/child/{index}")

    def fake_call(address: str, dest: str, path: str, method: str, *rest: Any) -> Any:
        if method.endswith("GetChildCount"):
            return 20
        if method.endswith("GetRoleName"):
            return "push button"
        if method.endswith("GetName"):
            return f"button {path}"
        if method.endswith("GetExtents"):
            return ((0, 0, 40, 20),)
        if method.endswith("GetChildCount"):
            return 20
        return None

    monkeypatch.setattr(atspi_linux, "_child", fake_child)
    monkeypatch.setattr(atspi_linux.reader, "_address", lambda: ":1.0")
    monkeypatch.setattr(atspi_linux.reader, "_call", fake_call)
    monkeypatch.setattr(atspi_linux, "focused_application", lambda: (":1.0", "/root"))

    rows = atspi_linux.elements()
    # Twenty children, so twenty rows and the twentieth among them. With the old ceiling
    # this walk stopped at twelve and the table read as complete.
    assert len(rows) >= 20, f"the walk returned {len(rows)} rows for a node with 20 children"
