"""Fake Windows message delivery and payload separately, like SendMessageTimeoutW."""

from __future__ import annotations

from typing import Any

import pytest

from drishti.engine import focusfield
from drishti.structure import uia_win, win_text


class NativeEdit:
    def __init__(self, text: str, *, count: int | None, length: int | None = 0) -> None:
        self.text = text
        self.count = count
        self.length = length

    def GetClassNameW(self, hwnd: int, buf: Any, capacity: int) -> int:
        buf.value = "RichEditD2DPT"
        return len(buf.value)

    def SendMessageTimeoutW(
        self, hwnd: int, msg: int, capacity: int, buf: Any, flags: int, timeout: int, result: Any
    ) -> int:
        assert hwnd == 42 and timeout > 0
        if msg == 0x000D:
            buf.value = self.text
            count = self.count
        elif msg == 0x000E:
            count = self.length
        elif msg == 0x00B0:
            count = 0
        else:
            pytest.fail(f"unexpected message {msg}")
        if count is None:
            return 0
        result._obj.value = count
        return 1


@pytest.mark.parametrize(
    ("text", "count", "length", "expected"),
    [("", None, 0, None), ("", 0, None, None), ("", 0, 3, None), ("", 3, 3, None),
     ("x" * 7, 7, 8, None), ("", 0, 0, ""), ("A👍", 3, 3, "A👍")],
    ids=["timeout", "length-read-refused", "zero-but-known-nonempty", "inconsistent-buffer",
         "capacity-is-not-a-complete-value", "genuinely-empty", "complete-unicode"],
)
def test_clip_or_failure_cannot_look_like_a_complete_value(
    text: str, count: int | None, length: int | None, expected: str | None
) -> None:
    assert win_text.read_edit_text(NativeEdit(text, count=count, length=length), 42, capacity=8) == expected


def test_the_helpers_native_field_read_does_not_turn_a_refusal_into_blank(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    def check(count: int | None) -> Any:
        edit = NativeEdit("", count=count)
        monkeypatch.setattr(focusfield, "_thread_info", lambda: (SimpleNamespace(hwndFocus=42), edit, None))
        return focusfield._windows()

    assert check(None) is None
    empty = check(0)
    assert empty is not None and empty.text == "" and empty.caret == 0


@pytest.mark.parametrize("value", [None, "", "the field's value"])
def test_focused_value_keeps_the_providers_distinction(value: str | None) -> None:
    from types import SimpleNamespace

    field = SimpleNamespace(GetValuePattern=lambda: SimpleNamespace(Value=value))
    auto = SimpleNamespace(GetFocusedControl=lambda: field)
    assert uia_win.focused_value(auto) == value
