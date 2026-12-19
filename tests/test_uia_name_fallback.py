"""A control's words are not always in `Name`, and a window can publish none at all.

The Windows walk read exactly one property for a control's label. Two things follow
from that, and both were real:

* frameworks that put the visible words somewhere else (HelpText on Java, Qt and older
  WinForms; an AutomationId on a control whose label is a sibling) came back nameless,
  so a line that named the control could not find it even though the platform had the
  words all along;
* a window whose toolkit publishes no words at all - every Tk 8.6 widget is in the tree
  with a correct box and an empty Name, HelpText and AutomationId - came back as a list
  of nameless boxes with nothing saying so, and the refusal then told the person the
  control was not on the screen.

These tests pin the fallback and the count. What a fake cannot prove is what Windows
reports for a real toolkit; `tests/test_element_helper_windows.py` walks a real Win32
window whose button Windows names, and pins the Tk case as the truthful degenerate one.
"""

from __future__ import annotations

import json
from typing import Any

from drishti.structure.uia_win import UiaReader


class FakeRect:
    def __init__(self, left: int, top: int, right: int, bottom: int) -> None:
        self.left, self.top, self.right, self.bottom = left, top, right, bottom


class Control:
    """A control with exactly the properties a toolkit fills, and nothing else.

    An attribute that is not set is left off the object on purpose: that is what the
    real client does for a property the provider does not answer, and `_prop` has to
    fall back to the live read rather than treat the absence as a name.
    """

    def __init__(self, **properties: Any) -> None:
        self.ControlTypeName = properties.pop("ControlTypeName", "ButtonControl")
        self.BoundingRectangle = FakeRect(0, 0, 40, 20)
        self.IsEnabled = True
        self.IsOffscreen = False
        self._children: list[Any] = properties.pop("children", [])
        for key, value in properties.items():
            setattr(self, key, value)

    def GetChildren(self) -> list[Any]:
        return list(self._children)

    def GetValuePattern(self) -> Any:
        raise RuntimeError("no value pattern")


def read(control: Control) -> list[Any]:
    return UiaReader(cache=False).read(control)


def test_a_control_with_no_name_is_named_from_its_help_text() -> None:
    """Java, Qt and older WinForms put the label a person sees in HelpText."""
    found = read(Control(Name="", HelpText="Save", AutomationId=""))
    assert [element.name for element in found] == ["Save"], found


def test_a_control_with_only_an_automation_id_is_named_from_it() -> None:
    """Last resort: a developer's handle is still a word to address the control by."""
    found = read(Control(Name="", HelpText="", AutomationId="btnSave"))
    assert [element.name for element in found] == ["btnSave"], found


def test_the_name_wins_over_the_help_text_and_the_id() -> None:
    found = read(Control(Name="Save", HelpText="Save the note", AutomationId="btnSave"))
    assert [element.name for element in found] == ["Save"], found


def test_a_property_a_provider_refuses_does_not_lose_the_element() -> None:
    """One unreadable property is not a reason to drop a control that has a name."""

    class Refuses(Control):
        @property
        def HelpText(self) -> str:
            raise OSError("the provider refused")

    found = read(Refuses(Name="Save"))
    assert [element.name for element in found] == ["Save"], found


def test_a_window_that_publishes_no_names_counts_the_controls_it_could_not_name() -> None:
    """Tk 8.6's shape: boxes, no words anywhere. The count is the honest part.

    Without it the caller cannot tell "the control you named is not here" from "this
    window publishes no names", and the second sentence is the true one.
    """
    reader = UiaReader(cache=False)
    window = Control(ControlTypeName="WindowControl", Name="drishti-probe", AutomationId="")
    pane = Control(ControlTypeName="PaneControl", Name="", HelpText="", AutomationId="")
    button = Control(ControlTypeName="ButtonControl", Name="", HelpText="", AutomationId="")
    window._children = [pane, button]

    found = reader.read(window)
    assert [element.name for element in found] == ["drishti-probe", "", ""], found
    assert reader.unnamed == 2, "two controls in that window carry no words, and the reader did not say so"


def test_the_dump_carries_the_count_of_controls_with_no_words(tmp_path: Any) -> None:
    """The number survives the file the helper writes, so a dump can be judged too."""
    reader = UiaReader(cache=False)
    window = Control(ControlTypeName="WindowControl", Name="drishti-probe")
    window._children = [Control(ControlTypeName="PaneControl", Name="")]
    reader.read(window)
    summary = reader.dump(str(tmp_path / "dump.json"), window)
    assert summary["unnamed"] == 1, summary
    payload = json.loads((tmp_path / "dump.json").read_text(encoding="utf-8"))
    assert payload["unnamed"] == 1, payload
