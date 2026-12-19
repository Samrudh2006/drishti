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
        self.asks: list[tuple[int, int, int]] = []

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

    def SendMessageTimeoutW(
        self, hwnd: Any, message: int, wparam: Any, buffer: Any, flags: int, wait: int, answered: Any
    ) -> int:
        """WM_GETTEXT, the way the code asks for a title.

        A `gone` window is refused the way Windows refuses a dead handle: the call answers
        0 and the buffer is left alone. `hung` refuses the same way, standing in for a
        window that does not answer inside the bound.
        """
        self.asks.append((int(message), int(flags), int(wait)))
        window = self._of(hwnd)
        if window.get("gone", False) or window.get("hung", False):
            return 0
        title = window.get("title", "")
        buffer.value = title
        return 1

    def GetWindowTextW(self, hwnd: Any, buffer: Any, size: int) -> int:
        raise AssertionError("GetWindowTextW dereferences the handle inside the call; nothing may call it")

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
            self.CurrentName = name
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

    monkeypatch.setattr(win_windows, "list_windows", lambda **_: [SimpleNamespace(hwnd=11, title="Notes - open")])
    # Two more seams, because the title no longer comes from UI Automation: the reader asks
    # user32 for each listed handle (`_title`), which needs a Windows ctypes build to load.
    # The skip being tested is the enumeration's - a cloaked window is not in the list - and
    # these two only let the match happen on this host.
    monkeypatch.setattr(win_windows, "_load", lambda name: object())
    monkeypatch.setattr(win_windows, "_title", lambda api, hwnd: "Notes - open")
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


def test_the_title_comes_from_the_message_queue_not_from_the_handle() -> None:
    """The read must not be GetWindowTextW, which dereferences the handle inside the call.

    Both earlier versions faulted with an access violation on a handle that died mid-call,
    the second one behind two IsWindow guards. No guard can close that gap, so the fix is
    a read the kernel refuses instead of dereferences. The fake raises if GetWindowTextW
    is touched at all, so this fails if the old call comes back.
    """
    from drishti.structure import win_windows

    api = User32([{"hwnd": 1, "title": "Save"}])
    assert win_windows._title(api, 1) == "Save"
    assert api.asks == [(win_windows._WM_GETTEXT, win_windows._SMTO_BLOCK | win_windows._SMTO_ABORTIFHUNG, 100)]


def test_a_dead_handle_has_no_title_and_the_list_carries_on() -> None:
    """A handle that dies after IsWindow is refused by the kernel, not dereferenced."""
    from drishti.structure import win_windows

    api = User32([{"hwnd": 1, "title": "Gone", "gone": True}, {"hwnd": 2, "title": "Here"}])
    assert win_windows._title(api, 1) == ""
    listed = win_windows.list_windows(user32=api, dwm=None, cloak=lambda h: False, rect_of=lambda h: (0, 0, 1, 1))
    assert [w.title for w in listed] == ["Here"], [w.title for w in listed]


def test_a_hung_window_is_refused_inside_the_bound() -> None:
    """SMTO_ABORTIFHUNG with 100 ms: a window that will not answer does not hold the walk."""
    from drishti.structure import win_windows

    api = User32([{"hwnd": 1, "title": "Hung", "hung": True}, {"hwnd": 2, "title": "Here"}])
    listed = win_windows.list_windows(user32=api, dwm=None, cloak=lambda h: False, rect_of=lambda h: (0, 0, 1, 1))
    assert [w.title for w in listed] == ["Here"], [w.title for w in listed]
    assert api.asks[0][1] & win_windows._SMTO_ABORTIFHUNG, "a hung app would hold the enumeration"


def test_the_window_in_front_is_named_rather_than_blank() -> None:
    """A window whose title could not be read is called something deliberate."""
    from drishti.structure import win_windows

    api = User32([{"hwnd": 1, "title": "", "class": "Notepad"}])
    api.GetForegroundWindow = lambda: 1  # type: ignore[method-assign]
    listed = win_windows.list_windows(user32=api, dwm=None, cloak=lambda h: False, rect_of=lambda h: (0, 0, 1, 1))
    assert [w.title for w in listed] == ["a window (Notepad)"], [w.title for w in listed]


def test_every_win32_call_in_this_file_has_a_pinned_signature() -> None:
    """A ctypes call without argtypes is a call whose ABI is a guess.

    The title call faulted with an illegal instruction where the call before it had
    faulted with an access violation, which is what a malformed call looks like. The
    functions that have not crashed yet are the same bug with better luck, so this reads
    the source and fails when a new `api.Something(...)` appears without a signature.
    """
    import inspect
    import re

    from drishti.structure import win_windows

    source = inspect.getsource(win_windows)
    called = set(re.findall(r"\bapi\.([A-Z][A-Za-z0-9_]*)\(", source))
    missing = called - set(win_windows._SIGNATURES)
    assert not missing, f"no pinned signature for {sorted(missing)}"


def test_a_signature_is_pinned_once_and_a_fake_backend_is_left_alone() -> None:
    """The real DLL gets its prototypes; a fake is already Python objects all the way down."""
    from drishti.structure import win_windows

    class Function:
        argtypes: list[Any] | None = None
        restype: Any = None

    class Library:
        def __init__(self) -> None:
            self.SendMessageTimeoutW = Function()
            self.IsWindow = Function()

    library = Library()
    win_windows._pin(library)
    assert library.SendMessageTimeoutW.argtypes is not None
    assert library.SendMessageTimeoutW.restype is not None
    assert library.IsWindow.argtypes is not None

    class Fake:
        def IsWindow(self, hwnd: Any) -> bool:
            return True

    win_windows._pin(Fake())  # no signatures to set, and not an error
