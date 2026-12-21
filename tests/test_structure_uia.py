"""The UI Automation walk, exercised with fake controls.

What a fake cannot prove is what Windows reports; what it does prove is that we
walk the tree in order, stop at the caps, skip what is not on screen, and turn
control types into roles the vocabulary understands.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from drishti.structure.elements import Snapshot, tree_from_json
from drishti.structure.uia_win import UiaReader, UiaUnavailable, merge_children, read_elements, role_for


class FakeRect:
    def __init__(self, left: int, top: int, right: int, bottom: int) -> None:
        self.left, self.top, self.right, self.bottom = left, top, right, bottom


class FakeValue:
    def __init__(self, value: str) -> None:
        self.Value = value


class FakeControl:
    def __init__(
        self,
        control_type: str = "ButtonControl",
        name: str = "Save",
        automation_id: str = "",
        rect: tuple[int, int, int, int] | None = (0, 0, 40, 20),
        enabled: bool = True,
        offscreen: bool = False,
        children: tuple[Any, ...] = (),
        value: str | None = None,
        broken: bool = False,
    ) -> None:
        self.ControlTypeName = control_type
        self.Name = name
        # The real client exposes the property both ways; the window match reads the
        # `Current*` form, which is what `ControlFromHandle` hands back on Windows.
        self.CurrentName = name
        self.AutomationId = automation_id
        self.BoundingRectangle = FakeRect(*rect) if rect else None
        self.IsEnabled = enabled
        self.IsOffscreen = offscreen
        self._children = list(children)
        self._value = value
        self._broken = broken

    def GetChildren(self) -> list[Any]:
        if self._broken:
            raise RuntimeError("element vanished")
        return list(self._children)

    def GetValuePattern(self) -> FakeValue:
        if self._value is None:
            raise RuntimeError("no value pattern")
        return FakeValue(self._value)


@pytest.mark.parametrize(
    "reported,role",
    [
        ("ButtonControl", "button"),
        ("EditControl", "edit"),
        ("RadioButtonControl", "radio"),
        ("DataItemControl", "listitem"),
        ("TitleBarControl", "window"),
        ("SomethingNewControl", "somethingnew"),
        ("", "pane"),
    ],
)
def test_control_types_become_roles(reported: str, role: str) -> None:
    assert role_for(reported) == role


def test_the_walk_is_depth_first_and_keeps_depth() -> None:
    tree = FakeControl(
        "WindowControl",
        "Notepad",
        children=(
            FakeControl("ButtonControl", "Save"),
            FakeControl("PaneControl", "Body", children=(FakeControl("EditControl", "Text", value="hi"),)),
        ),
    )
    elements = UiaReader().read(tree)
    assert [(e.role, e.name, e.depth) for e in elements] == [
        ("window", "Notepad", 0),
        ("button", "Save", 1),
        ("pane", "Body", 1),
        ("edit", "Text", 2),
    ]


def test_actions_come_from_the_role_and_value_from_the_value_pattern() -> None:
    elements = UiaReader().read(FakeControl("EditControl", "Search", value="rock"))
    assert elements[0].actions == frozenset({"type", "click", "focus"})
    assert elements[0].value == "rock"


def test_offscreen_empty_and_nameless_nodes_are_skipped() -> None:
    root = FakeControl(
        "WindowControl",
        "App",
        children=(
            FakeControl("ButtonControl", "Hidden", offscreen=True),
            FakeControl("ButtonControl", "Zero", rect=(10, 10, 10, 10)),
            FakeControl("TextControl", "", rect=(0, 0, 5, 5)),
            FakeControl("ButtonControl", "Visible"),
        ),
    )
    reader = UiaReader()
    elements = reader.read(root)
    assert [e.name for e in elements] == ["App", "Visible"]
    assert reader.skipped == 3


def test_a_control_that_vanishes_does_not_end_the_read() -> None:
    root = FakeControl(
        "WindowControl",
        "App",
        children=(FakeControl("ButtonControl", "Gone", broken=True), FakeControl("ButtonControl", "Here")),
    )
    reader = UiaReader()
    elements = reader.read(root)
    assert [e.name for e in elements] == ["App", "Here"]
    assert reader.errors == 1


def test_the_element_cap_stops_the_walk() -> None:
    many = tuple(FakeControl("ButtonControl", f"B{i}") for i in range(50))
    reader = UiaReader(max_elements=5)
    elements = reader.read(FakeControl("WindowControl", "App", children=many))
    assert len(elements) == 5
    assert reader.skipped >= 1


def test_the_depth_cap_stops_the_walk() -> None:
    deep: Any = FakeControl("ButtonControl", "Deep")
    for level in range(6):
        deep = FakeControl("PaneControl", f"P{level}", children=(deep,))
    reader = UiaReader(max_depth=2)
    elements = reader.read(deep)
    assert max(e.depth for e in elements) <= 2
    assert reader.skipped >= 1


def test_an_unreadable_element_does_not_hide_the_rest() -> None:
    class Exploding(FakeControl):
        def __init__(self) -> None:
            pass

        @property
        def ControlTypeName(self) -> str:
            raise RuntimeError("stale pointer")

    root = FakeControl("WindowControl", "App", children=(Exploding(), FakeControl("ButtonControl", "Ok")))
    reader = UiaReader()
    assert [e.name for e in reader.read(root)] == ["App", "Ok"]
    assert reader.errors >= 1


def test_a_dump_is_json_another_box_can_render(tmp_path: Path) -> None:
    root = FakeControl("WindowControl", "Notepad", children=(FakeControl("ButtonControl", "Save"),))
    path = tmp_path / "tree.json"
    summary = UiaReader().dump(str(path), root)
    assert summary["elements"] == 2
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["skipped"] == 0 and payload["errors"] == 0
    elements = tree_from_json(payload)
    assert '[2] button "Save" (click)' in Snapshot(elements).render()


class FakeWindow:
    """One entry of the user32 window list: a handle and the label the enumeration gives it.

    The name a window is picked by comes from the element now, not from this list, so the
    title here is only the label - the match runs against `CurrentName` below.
    """

    def __init__(self, hwnd: int, title: str) -> None:
        self.hwnd = hwnd
        self.title = title


class HandleAuto:
    """UI Automation, answering by handle the way ControlFromHandle does."""

    def __init__(self) -> None:
        self.by_handle = {
            11: FakeControl("WindowControl", "Calculator"),
            22: FakeControl("WindowControl", "Notepad"),
        }
        self.asked: list[int] = []
        self.foreground = self.by_handle[11]

    def ControlFromHandle(self, handle: int) -> Any:
        self.asked.append(handle)
        return self.by_handle[handle]

    def GetForegroundControl(self) -> Any:
        return self.foreground

    def GetRootControl(self) -> Any:  # must never be used to find a window
        raise AssertionError("the root's children were walked to find a window")


def test_the_window_can_be_picked_by_title(monkeypatch: pytest.MonkeyPatch) -> None:
    """The handle comes from user32, and UI Automation is asked for that handle.

    Walking the root's children to match a Name crashed the Windows lane with an access
    violation inside uiautomation's GetNextSiblingControl. The list of windows is a call
    we already make, and ControlFromHandle is what GetForegroundControl uses.
    """
    from drishti.structure import win_windows

    auto = HandleAuto()
    windows = [FakeWindow(11, "Calculator"), FakeWindow(22, "Untitled - Notepad")]
    monkeypatch.setattr(win_windows, "list_windows", lambda **_: windows)
    # The title is read from user32, not from the element: a window can be titled there
    # and publish no UI Automation name at all, and matching on the name returned nothing
    # for a window that was plainly there.
    monkeypatch.setattr(win_windows, "_title", lambda _api, hwnd: {11: "Calculator", 22: "Untitled - Notepad"}[hwnd])
    monkeypatch.setattr(win_windows, "_load", lambda _name: object())
    reader = UiaReader(auto)
    assert reader.window("notepad").Name == "Notepad"
    assert auto.asked[-1] == 22, "the handle that was asked for was not the matched window's"
    assert reader.window().Name == "Calculator"
    with pytest.raises(UiaUnavailable, match="no window title contains"):
        reader.window("Excel")


def test_without_the_client_it_says_so_instead_of_crashing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Absence of the client is simulated, not assumed from the platform.

    This test passed on Linux and failed on Windows, where the [uia] extra really
    does install uiautomation: it asserted a raise that only happens where the
    module is missing, so it was testing the machine rather than the code.
    """
    monkeypatch.setitem(sys.modules, "uiautomation", None)
    with pytest.raises(UiaUnavailable, match="uiautomation is not available"):
        UiaReader().auto()


def test_read_elements_helper_takes_the_client() -> None:
    class Auto:
        def GetForegroundControl(self) -> Any:
            return FakeControl("WindowControl", "App", children=(FakeControl("ButtonControl", "Go"),))

    assert [e.name for e in read_elements(Auto())] == ["App", "Go"]


def test_merge_children_flattens_deep_indentation() -> None:
    deep = FakeControl("PaneControl", "P0", children=(FakeControl("PaneControl", "P1", children=(FakeControl("ButtonControl", "Deep"),)),))
    merged = merge_children(UiaReader().read(deep))
    assert max(e.depth for e in merged) == 2


class FakeAutomation:
    """The two calls the reader makes to UI Automation, and nothing else."""

    def __init__(self, root: Any, foreground: Any) -> None:
        self._root = root
        self._foreground = foreground

    def GetRootControl(self) -> Any:
        return self._root

    def GetForegroundControl(self) -> Any:
        return self._foreground


def test_a_named_window_is_read_when_no_automation_object_was_passed(monkeypatch: Any) -> None:
    """`read_elements(title_contains=...)` means that window, whoever supplies UI Automation.

    This was a real red on the Windows lane: tests/test_elements_windows.py asks for its own
    probe window, passes no automation object, and was handed the window in front instead -
    the runner's hosted agent - so it asserted about a window it had not made. The title was
    only honoured in the branch where an `auto` was passed in.
    """
    from drishti.structure import uia_win, win_windows

    # This test is about the reader's own title lookup, and on Windows read_elements hands
    # that lookup to the element helper process - where a fake control cannot go. Run 50879539951
    # (shard 4) failed here with "no window title contains 'probe'" because the helper read the
    # real desktop instead of these fakes. IN_THE_HELPER is the mode that code runs in inside
    # that helper, which is exactly the path this test is written for.
    monkeypatch.setattr(uia_win, "IN_THE_HELPER", True)

    wanted = FakeControl("WindowControl", "drishti-element-probe", children=(FakeControl("ButtonControl", "Save"),))
    other = FakeControl("WindowControl", "the window in front", children=(FakeControl("ButtonControl", "Cancel"),))
    auto = HandleAuto()
    auto.by_handle = {11: other, 33: wanted}
    auto.foreground = other
    monkeypatch.setattr(UiaReader, "auto", lambda self: auto)
    monkeypatch.setattr(
        win_windows,
        "list_windows",
        lambda **_: [FakeWindow(11, "the window in front"), FakeWindow(33, "drishti-element-probe")],
    )
    titles = {11: "the window in front", 33: "drishti-element-probe"}
    monkeypatch.setattr(win_windows, "_title", lambda _api, hwnd: titles[hwnd])
    monkeypatch.setattr(win_windows, "_load", lambda _name: object())

    names = [element.name for element in read_elements(title_contains="probe")]
    assert "Save" in names, names
    assert "Cancel" not in names, f"read the window in front instead of the named one: {names}"
    # The title now comes from user32 and the element is only asked for once a title has
    # matched, so the one that was read is the last one asked.
    assert auto.asked[-1] == 33, f"the handle came from somewhere other than the window list: {auto.asked}"


def test_a_window_with_no_automation_name_is_still_found_by_its_title(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The case that made the Windows click check report an empty screen.

    The check asked for "Notepad", the window was there - its own rectangle lookup found it
    seconds later - and the reader returned nothing, because the match was on UI Automation's
    `CurrentName` and that window published none. A person saying "type in Notepad" gets the
    same empty answer, so this is the product's lookup and not the check's.
    """
    from drishti.structure import win_windows

    auto = HandleAuto()
    auto.by_handle[22] = FakeControl("WindowControl", "")  # user32 has a title; UIA has none
    monkeypatch.setattr(win_windows, "list_windows", lambda **_: [FakeWindow(22, "Untitled - Notepad")])
    monkeypatch.setattr(win_windows, "_title", lambda _api, hwnd: "Untitled - Notepad")
    monkeypatch.setattr(win_windows, "_load", lambda _name: object())

    found = UiaReader(auto).window("notepad")
    assert found is auto.by_handle[22], "a window titled by user32 and unnamed by UIA must still be found"
