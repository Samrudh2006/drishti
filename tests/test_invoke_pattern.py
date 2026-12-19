"""Asking a control to press itself, before anything takes the pointer.

`InvokePattern` is the call a UI Automation control publishes for exactly this: no pointer,
no keys, no injected events, nothing taken from the person. It is the first mechanism a
press should try, because it is the only one that costs nothing - and it was missing from
the product entirely, which is why pressing a control by name always moved the mouse.

What a fake cannot prove is that a real control accepts the invoke. These tests prove the
rules around it: the pattern is used when it exists, its absence is an answer rather than
a fault, and the walk finds the control the table named.
"""

from __future__ import annotations

import sys
from typing import Any

import pytest

from drishti.structure import reader, win_helper
from drishti.structure.uia_win import invoke, invoke_named


class Pattern:
    def __init__(self, refuses: bool = False) -> None:
        self.calls = 0
        self.refuses = refuses

    def Invoke(self) -> None:
        self.calls += 1
        if self.refuses:
            raise RuntimeError("the provider refused")


class Control:
    def __init__(self, name: str, pattern: Pattern | None = None, children: tuple[Any, ...] = ()) -> None:
        self.Name = name
        self._pattern = pattern
        self._children = list(children)

    def GetInvokePattern(self) -> Pattern:
        if self._pattern is None:
            raise RuntimeError("this control publishes no pattern")
        return self._pattern

    def GetChildren(self) -> list[Any]:
        return list(self._children)


class Auto:
    def __init__(self, root: Control) -> None:
        self._root = root

    def GetForegroundControl(self) -> Control:
        return self._root


def test_a_control_that_publishes_an_invoke_pattern_is_invoked() -> None:
    pattern = Pattern()
    control = Control("Save", pattern)
    assert invoke(control) == (True, "")
    assert pattern.calls == 1, "the pattern was found and not invoked"


def test_a_control_with_no_pattern_is_an_answer_not_a_fault() -> None:
    invoked, why = invoke(Control("Save"))
    assert invoked is False
    assert "no invoke pattern" in why, why


def test_a_pattern_that_refuses_says_so_instead_of_claiming_a_press() -> None:
    invoked, why = invoke(Control("Save", Pattern(refuses=True)))
    assert invoked is False
    assert "refused the invoke" in why, why


def test_the_named_control_is_found_in_the_walk_and_invoked_by_its_own_pattern() -> None:
    pattern = Pattern()
    root = Control("Untitled - Notepad", children=(Control("Other"), Control("Save", pattern)))
    assert invoke_named(Auto(root), "save") == (True, "")
    assert pattern.calls == 1


def test_a_name_that_is_not_in_the_window_is_not_guessed_at() -> None:
    pattern = Pattern()
    root = Control("Untitled - Notepad", children=(Control("Save", pattern),))
    invoked, why = invoke_named(Auto(root), "Cancel")
    assert invoked is False
    assert "no control named 'Cancel'" in why, why
    assert pattern.calls == 0, "a control that was not named was invoked"


def test_the_helper_answers_an_invoke_request(monkeypatch: pytest.MonkeyPatch) -> None:
    from drishti.structure import uia_win

    seen: dict[str, Any] = {}

    def fake(auto: Any, name: str, *, title_contains: str = "") -> tuple[bool, str]:
        seen["name"] = name
        seen["title"] = title_contains
        return True, ""

    monkeypatch.setattr(uia_win, "invoke_named", fake)
    answer = win_helper._answer("invoke", {"name": "Save", "title": "Notepad"})
    assert answer["ok"] is True and answer["invoked"] is True, answer
    assert seen == {"name": "Save", "title": "Notepad"}, seen


def test_the_reader_asks_the_helper_for_an_invoke() -> None:
    from drishti.structure.reader_process import ProcessReader

    asked: list[tuple[str, dict[str, Any]]] = []

    class Fake(ProcessReader):
        def _ask(self, op: str, **fields: Any) -> dict[str, Any]:
            asked.append((op, fields))
            return {"ok": True, "invoked": True, "why": ""}

    assert Fake().invoke("Save", "Notepad") == (True, "")
    assert asked == [("invoke", {"name": "Save", "title": "Notepad"})], asked


def test_a_desktop_without_an_invoke_action_says_so_rather_than_pretending() -> None:
    if sys.platform == "win32":
        pytest.skip("this test pins the sentence a desktop without the action gives")
    invoked, why = reader.invoke_named("Save")
    assert invoked is False
    assert "not wired on this desktop" in why, why
