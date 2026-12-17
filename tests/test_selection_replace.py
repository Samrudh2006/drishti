"""A replacement is reported as done only when the control's text shows it.

`WindowsSelection.replace` used to return True as soon as the paste was sent, and that
True became the sentence "replaced the selection with the X version". The control is
read before and after now, and an unreadable control answers False.

Unexecuted on Windows: the uiautomation path itself cannot run here. What this file pins
is the logic around it - what counts as confirmed, what happens when the text does not
change, and that the person's clipboard is put back - against a fake control that
behaves the way the real one does.
"""

from __future__ import annotations

from typing import Any

import pytest

from drishti import readback
from drishti.client import selection


class FakeRange:
    def __init__(self, text: str) -> None:
        self.text = text

    def GetText(self, _limit: int) -> str:
        return self.text


class FakePattern:
    def __init__(self, control: "FakeControl") -> None:
        self.control = control
        self.DocumentRange = FakeRange(control.text)

    def GetSelection(self) -> list[FakeRange]:
        return [FakeRange(self.control.text)] if self.control.text else []


class FakeControl:
    def __init__(self, text: str, *, paste: bool = True) -> None:
        self.text = text
        self.paste = paste
        self.Name = "Document"

    def GetTextPattern(self) -> Any:
        return FakePattern(self)


class FakeAuto:
    def __init__(self, control: FakeControl) -> None:
        self.control = control
        self.clipboard = "the person's own clipboard"
        self.pastes = 0

    def GetFocusedControl(self) -> FakeControl:
        return self.control

    def GetRootControl(self) -> Any:
        return type("Root", (), {"Name": "Notepad"})()

    def GetClipboardText(self) -> str:
        return self.clipboard

    def SetClipboardText(self, text: str) -> None:
        self.clipboard = text

    def SendKeys(self, keys: str, waitTime: float = 0.0) -> None:
        self.pastes += 1
        if self.control.paste:
            self.control.text = self.clipboard


def writer(auto: FakeAuto) -> selection.WindowsSelection:
    w = selection.WindowsSelection()
    w._uia = lambda: auto  # type: ignore[method-assign]
    return w


def test_a_paste_that_landed_is_reported_as_done() -> None:
    auto = FakeAuto(FakeControl("teh cat sat"))
    assert writer(auto).replace("the cat sat") is True
    assert auto.control.text == "the cat sat"


def test_a_paste_that_did_not_land_is_not_reported_as_done() -> None:
    """The control ignored the keys: the answer has to be False, not True."""
    auto = FakeAuto(FakeControl("teh cat sat", paste=False))
    assert writer(auto).replace("the cat sat") is False, (
        "the paste was sent and nothing changed, and the writer still said the replacement happened"
    )


def test_a_control_that_cannot_be_read_back_is_not_reported_as_done() -> None:
    class Blind(FakeAuto):
        def GetFocusedControl(self) -> Any:
            return None

    auto = Blind(FakeControl("teh cat sat"))
    assert writer(auto).replace("the cat sat") is False


def test_the_persons_clipboard_is_put_back() -> None:
    auto = FakeAuto(FakeControl("teh cat sat"))
    assert writer(auto).replace("the cat sat") is True
    assert auto.clipboard == "the person's own clipboard", "the paste left the replacement on the person's clipboard"


def test_the_confirmation_rule_itself() -> None:
    assert selection.replacement_landed("old", "new", "a new b") is True
    assert selection.replacement_landed(None, "new", "a new b") is True
    assert selection.replacement_landed("old", "new", "old still") is False
    assert selection.replacement_landed("old", "new", None) is False
    assert selection.replacement_landed("old", "new", "nothing") is False


class LateAuto(FakeAuto):
    """A control whose text arrives a read or two after the paste.

    The paste is applied by the target app on its own thread, so the read straight after
    the keys can land first. That is what made the runner's typed line refuse its own
    last characters, and the same shape here would report a replacement that happened as
    one that did not.
    """

    def __init__(self, control: FakeControl, *, arrives_after: int | None) -> None:
        super().__init__(control)
        self.arrives_after = arrives_after
        self.reads = 0

    def GetFocusedControl(self) -> FakeControl:
        self.reads += 1
        if self.arrives_after is not None and self.reads >= self.arrives_after:
            self.control.text = self.clipboard
        return self.control


@pytest.fixture(autouse=True)
def short_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same shape, in milliseconds, so a replacement that never lands is quick."""
    monkeypatch.setattr(readback, "DEADLINE_S", 0.2)
    monkeypatch.setattr(readback, "STEP_S", 0.01)


def test_a_replacement_that_arrives_a_read_late_is_still_reported_as_done() -> None:
    # `paste=False`: the keys are sent and the control applies them on its own schedule,
    # which is the race. LateAuto lands the text on the third read.
    auto = LateAuto(FakeControl("teh cat sat", paste=False), arrives_after=3)
    assert writer(auto).replace("the cat sat") is True, "a replacement that landed was reported as missing"
    assert auto.reads >= 3, f"the control was not read again ({auto.reads} reads)"


def test_a_replacement_that_never_arrives_is_still_not_reported_as_done() -> None:
    auto = LateAuto(FakeControl("teh cat sat", paste=False), arrives_after=None)
    assert writer(auto).replace("the cat sat") is False
    assert auto.reads > 1, "the control was read once and the answer was taken from that"
