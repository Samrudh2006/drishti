"""Which windows count: the predicate, and the reader that uses it.

Windows reports windows a person cannot see as visible. These tests pin the four
answers that keep them out of the element table - cloaked, minimized, invisible,
shell furniture - and the two that let a real window in, using a fake user32 and
a fake DWM so the rules run on a machine with no Windows at all.
"""

from __future__ import annotations

import ctypes
from typing import Any

import pytest
from types import SimpleNamespace

from drishti.structure.win_windows import (
    DWMWA_CLOAKED,
    SHELL_CLASSES,
    Window,
    is_cloaked,
    list_windows,
    window_rect,
)


class Dwm:
    def __init__(self, cloaked: dict[int, int] | None = None, rects: dict[int, tuple[int, int, int, int]] | None = None, fail: bool = False) -> None:
        self.cloaked = cloaked or {}
        self.rects = rects or {}
        self.fail = fail
        self.asked: list[tuple[int, int]] = []

    def DwmGetWindowAttribute(self, hwnd: Any, attribute: int, out: Any, size: int) -> int:
        handle = int(hwnd.value or hwnd)
        self.asked.append((handle, attribute))
        if self.fail:
            return -1
        if attribute == DWMWA_CLOAKED:
            ctypes.cast(out, ctypes.POINTER(ctypes.c_uint32))[0] = self.cloaked.get(handle, 0)
            return 0
        left, top, width, height = self.rects.get(handle, (0, 0, 0, 0))
        pointer = ctypes.cast(out, ctypes.POINTER(ctypes.c_int32))
        pointer[0], pointer[1], pointer[2], pointer[3] = left, top, left + width, top + height
        return 0


class User32:
    """Enough of user32 for the list: five predicates and the enumeration."""

    def __init__(self, windows: list[dict[str, Any]], foreground: int = 0) -> None:
        self.windows = windows
        self.foreground = foreground

    def GetForegroundWindow(self) -> int:
        return self.foreground

    def EnumWindows(self, callback: Any, extra: int) -> bool:
        for window in self.windows:
            callback(ctypes.c_void_p(window["hwnd"]), ctypes.c_void_p(extra))
        return True

    def IsWindow(self, hwnd: Any) -> bool:
        """Whether the handle is still a window: a `gone` one died after being listed."""
        return not bool(self._of(hwnd).get("gone", False))

    def IsWindowVisible(self, hwnd: Any) -> bool:
        return bool(self._of(hwnd).get("visible", True))

    def IsIconic(self, hwnd: Any) -> bool:
        return bool(self._of(hwnd).get("iconic", False))

    def GetWindowTextLengthW(self, hwnd: Any) -> int:
        return len(self._of(hwnd).get("title", ""))

    def GetWindowTextW(self, hwnd: Any, buffer: Any, size: int) -> int:
        title = self._of(hwnd).get("title", "")
        buffer.value = title
        return len(title)

    def GetClassNameW(self, hwnd: Any, buffer: Any, size: int) -> int:
        name = self._of(hwnd).get("class", "Chrome_WidgetWin_1")
        buffer.value = name
        return len(name)

    def _of(self, hwnd: Any) -> dict[str, Any]:
        handle = int(hwnd.value or hwnd)
        for window in self.windows:
            if window["hwnd"] == handle:
                return window
        raise KeyError(handle)


def test_a_plain_window_is_listed_with_its_drawn_box() -> None:
    user32 = User32([{"hwnd": 10, "title": "Notepad"}])
    dwm = Dwm(rects={10: (100, 50, 800, 600)})
    found = list_windows(user32=user32, dwm=dwm)
    assert found == [Window(10, "Notepad", (100, 50, 800, 600), False)]


def test_a_cloaked_window_is_not_listed() -> None:
    """Another virtual desktop: visible to Windows, drawn nowhere."""
    user32 = User32([{"hwnd": 10, "title": "Hidden"}, {"hwnd": 11, "title": "Shown"}])
    dwm = Dwm(cloaked={10: 1})
    assert [w.title for w in list_windows(user32=user32, dwm=dwm)] == ["Shown"]


def test_a_minimized_window_is_not_listed() -> None:
    user32 = User32([{"hwnd": 10, "title": "Min"}, {"hwnd": 11, "title": "Open"}])
    user32.windows[0]["iconic"] = True
    assert [w.title for w in list_windows(user32=user32, dwm=Dwm())] == ["Open"]


def test_an_invisible_window_is_not_listed() -> None:
    user32 = User32([{"hwnd": 10, "title": "Ghost"}, {"hwnd": 11, "title": "Open"}])
    user32.windows[0]["visible"] = False
    assert [w.title for w in list_windows(user32=user32, dwm=Dwm())] == ["Open"]


@pytest.mark.parametrize("shell_class", sorted(SHELL_CLASSES))
def test_the_shells_own_windows_are_not_listed(shell_class: str) -> None:
    user32 = User32([{"hwnd": 10, "title": "Desktop", "class": shell_class}, {"hwnd": 11, "title": "Open"}])
    assert [w.title for w in list_windows(user32=user32, dwm=Dwm())] == ["Open"]


def test_an_untitled_window_counts_only_when_it_is_in_front() -> None:
    user32 = User32([{"hwnd": 10, "title": ""}, {"hwnd": 11, "title": ""}], foreground=11)
    found = list_windows(user32=user32, dwm=Dwm())
    assert [w.hwnd for w in found] == [11]
    assert found[0].foreground is True


def test_one_window_that_will_not_answer_does_not_end_the_list() -> None:
    user32 = User32([{"hwnd": 10, "title": "Bad"}, {"hwnd": 11, "title": "Good"}])

    def cloak(hwnd: int) -> bool:
        if hwnd == 10:
            raise RuntimeError("the window went away mid-enumeration")
        return False

    assert [w.title for w in list_windows(user32=user32, cloak=cloak, rect_of=lambda h: (0, 0, 1, 1))] == ["Good"]


def test_cloaked_is_read_from_dwm_and_fails_open() -> None:
    assert is_cloaked(10, Dwm(cloaked={10: 1})) is True
    assert is_cloaked(10, Dwm(cloaked={10: 0})) is False
    assert is_cloaked(10, Dwm(fail=True)) is False, "a DWM call that fails must not hide every window"
    assert is_cloaked(0, Dwm()) is False


def test_the_box_is_the_drawn_one_not_the_border_one() -> None:
    dwm = Dwm(rects={10: (5, 6, 700, 500)})
    assert window_rect(10, dwm) == (5, 6, 700, 500)
    assert window_rect(10, Dwm(fail=True)) == (0, 0, 0, 0)


def test_the_reader_skips_a_cloaked_window_by_title(monkeypatch: pytest.MonkeyPatch) -> None:
    """The predicate is only useful if the read path uses it."""
    from drishti.structure import uia_win

    class Control:
        def __init__(self, name: str, hwnd: int) -> None:
            self.Name = name
            self.NativeWindowHandle = hwnd

    class Auto:
        def __init__(self) -> None:
            self.asked: list[int] = []

        def ControlFromHandle(self, hwnd: int) -> Any:
            self.asked.append(hwnd)
            return Control("Notes - open", hwnd)

    # The skip lives in the enumeration now: list_windows drops a cloaked window, and the
    # reader asks for a handle from that list instead of walking the desktop's children.
    # The cloaked one is not in the list, so it cannot be the window that is read.
    from drishti.structure import win_windows

    monkeypatch.setattr(win_windows, "list_windows", lambda: [SimpleNamespace(hwnd=11, title="Notes - open")])
    auto = Auto()
    reader = uia_win.UiaReader(auto)
    assert reader.window("notes").NativeWindowHandle == 11
    assert auto.asked == [11], "the reader did not ask for the window the list offered"


def test_a_window_that_died_after_being_listed_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Windows lane crashed four times inside GetWindowTextW on a dead handle.

    EnumWindows lists a window, the window is destroyed, and the title read faults with an
    access violation - which no Python `except` can catch, because it is not an exception.
    IsWindow immediately before the read is the only thing that can be done from Python:
    it narrows the gap to the microseconds after the check, and a window that has gone is
    not a window to report.
    """
    from drishti.structure import win_windows

    api = User32([{"hwnd": 1, "title": "Gone", "gone": True}, {"hwnd": 2, "title": "Here"}])
    listed = win_windows.list_windows(user32=api, dwm=None, cloak=lambda h: False, rect_of=lambda h: (0, 0, 1, 1))
    assert [w.title for w in listed] == ["Here"], [w.title for w in listed]


def test_a_title_is_read_in_one_call_not_two() -> None:
    """A handle can die between two calls on it, so there is only one.

    The lane crashed inside GetWindowTextW after GetWindowTextLengthW had already
    succeeded: the window died between the two touches. An API that offers no length
    method at all proves the read is single - if `_title` asked for a length first, this
    would fail with AttributeError rather than return a title.
    """

    class OneCall:
        def __init__(self) -> None:
            self.reads = 0

        def GetWindowTextW(self, hwnd: object, buffer: object, size: int) -> int:
            self.reads += 1
            buffer.value = "Save"  # type: ignore[attr-defined]
            return len("Save")

    api = OneCall()
    from drishti.structure import win_windows

    assert win_windows._title(api, 1) == "Save"
    assert api.reads == 1, "one call, so there is no window between two"
