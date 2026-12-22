"""A window that is focused is not a window that takes typed text, and the answer must say so.

Run 50953440705, shard 3, on 22 December: the poster typed into a Tk app, Tk dropped every
character, and the answer read

    posted 7 messages to python.exe (pid 5364) [TkChild]

with nothing to say the line may have gone nowhere. The caveat existed already, but only on
the path that falls back to the app's top-level window. The focus poll had found a widget -
which is where Tk puts the focus - and skipped it.

These tests are pure: the desktop is faked, so they run on any machine. The Windows test that
caught this is `test_text_arrives_in_the_focused_field_with_the_app_behind` in
`test_background_windows.py`, and it can only run where there is a desktop.
"""

from __future__ import annotations

from typing import Any

from drishti.act import win_post
from drishti.act.background import Target

APP = Target(pid=5364, started=7, name="python.exe (pid 5364)")
TOP = 4242
FOCUS = 4300
FIELD = 4400
NOTE = "if the line does not arrive"


class _User32:
    def GetWindowThreadProcessId(self, _hwnd: Any, _out: Any) -> int:
        return 11


class _Desk(win_post.WinDesk):
    """A desktop whose answers are chosen by the test, with no Windows behind it."""

    def __init__(self, *, klass: str = "", focus: int = 0, field: int = 0, owns_top: bool = True) -> None:
        self._user32: Any = _User32()
        self._klass = klass
        self._focus = focus
        self._field = field
        self._owns_top = owns_top

    def _top_window(self, pid: int) -> int:
        return TOP

    def _focused_window(self, thread: int, target: Target) -> int:
        return self._focus

    def _field_under(self, top: int, target: Target) -> int:
        return self._field

    def _class_of(self, handle: int) -> str:
        return self._klass

    def owner(self, handle: int) -> tuple[int, int] | None:
        return (APP.pid, APP.started) if self._owns_top else None


def test_a_focus_on_a_widget_carries_the_caveat_the_frame_gets() -> None:
    handle, note = _Desk(klass="TkChild", focus=FOCUS).keys_to(APP)
    assert handle == FOCUS, handle
    assert NOTE in note, note
    assert "gave no field to type into" in note, note


def test_a_focus_on_a_text_field_says_nothing() -> None:
    """The case that works: Notepad's own Edit takes the characters, so there is no caveat."""
    handle, note = _Desk(klass="Edit", focus=FOCUS).keys_to(APP)
    assert handle == FOCUS, handle
    assert note == "", note


def test_a_field_found_under_the_window_says_nothing() -> None:
    handle, note = _Desk(klass="TkChild", field=FIELD).keys_to(APP)
    assert (handle, note) == (FIELD, ""), (handle, note)


def test_the_top_level_window_still_carries_it() -> None:
    handle, note = _Desk(klass="TkTopLevel", owns_top=True).keys_to(APP)
    assert handle == TOP, handle
    assert NOTE in note, note


def test_a_top_window_that_is_not_the_app_is_no_window() -> None:
    handle, note = _Desk(klass="TkTopLevel", owns_top=False).keys_to(APP)
    assert handle == 0, handle
    assert "has no window open that takes keys" in note, note
