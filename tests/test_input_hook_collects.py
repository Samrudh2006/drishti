"""The input hook collects, and the pump does the work.

The hook procedures run inside the system's input path, on every key and mouse event on
the machine. This test proves the shape from the outside: it installs the real
`run_hook` against a fake user32, has the fake deliver a key event from inside
`GetMessageW` the way Windows does, and reads the monitor at the moment the hook
procedure returns. Nothing may have happened yet - the event is in the queue - and it
must have happened by the time the pump has come back round.
"""

from __future__ import annotations

import ctypes
from typing import Any

import pytest

from drishti.act import interrupt_win
from drishti.act.interrupt import UserInputMonitor
from drishti.killswitch import KillSwitch

VK_A = 0x41


class FakeUser32:
    """Enough of user32 to install both hooks and pump one event through them."""

    def __init__(self, struct: Any) -> None:
        self.procs: list[Any] = []
        self.calls: list[str] = []
        self.posted: list[tuple[int, int]] = []
        self.struct = struct
        self.events_seen_at_return: list[int] = []
        self.monitor: UserInputMonitor | None = None
        self.turns = 0

    def PeekMessageW(self, *_args: Any) -> int:
        return 0

    def SetWindowsHookExW(self, kind: int, proc: Any, _module: Any, _thread: int) -> int:
        self.calls.append(f"set:{kind}")
        self.procs.append(proc)
        return 100 + len(self.procs)

    def UnhookWindowsHookEx(self, _hook: Any) -> int:
        self.calls.append("unhook")
        return 1

    def CallNextHookEx(self, _hook: Any, _code: int, _wparam: Any, _lparam: Any) -> int:
        self.calls.append("next")
        return 0

    def PostThreadMessageW(self, thread: int, message: int, _wparam: Any, _lparam: Any) -> int:
        self.posted.append((thread, message))
        return 1

    def GetMessageW(self, *_args: Any) -> int:
        """One key event, delivered the way Windows delivers it: inside the call."""
        self.turns += 1
        if self.turns > 1:
            return 0  # WM_QUIT
        self.procs[0](0, interrupt_win.WM_KEYDOWN, ctypes.addressof(self.struct))
        assert self.monitor is not None
        self.events_seen_at_return.append(self.monitor.user_events)
        return 1


class FakeKernel:
    def GetModuleHandleW(self, _name: Any) -> int:
        return 0

    def GetCurrentThreadId(self) -> int:
        return 4242


def _run(monkeypatch: pytest.MonkeyPatch) -> tuple[FakeUser32, UserInputMonitor]:
    info = interrupt_win.KBDLLHOOKSTRUCT(vkCode=VK_A, scanCode=0, flags=0, time=0, dwExtraInfo=0)
    user32 = FakeUser32(info)
    monitor = UserInputMonitor(KillSwitch(window_s=1.0))
    user32.monitor = monitor
    # HOOKPROC is a Windows-only type: a plain CFUNCTYPE is the same calling convention,
    # which is how the rest of the Windows code is exercised off Windows.
    monkeypatch.setattr(
        interrupt_win,
        "HOOKPROC",
        ctypes.CFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, ctypes.c_size_t, ctypes.c_size_t),
    )
    interrupt_win.run_hook(monitor, api=(user32, FakeKernel()))
    return user32, monitor


def test_the_hook_procedure_hands_the_event_to_the_pump_instead_of_acting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The counter is still zero when the hook procedure returns, and one after the drain.

    If the procedure called the monitor itself, the first number would be one: that is
    the work happening inside the input path, which is the shape that took the Windows
    lane down.
    """
    user32, monitor = _run(monkeypatch)
    assert user32.events_seen_at_return == [0], "the hook procedure did the work inside the hook"
    assert monitor.user_events == 1, "the pump did not drain what the hook collected"


def test_the_hook_still_passes_every_key_on(monkeypatch: pytest.MonkeyPatch) -> None:
    user32, _monitor = _run(monkeypatch)
    assert user32.calls.count("next") == 1
    assert user32.calls[:2] == ["set:13", "set:14"], user32.calls  # keyboard, then mouse


def test_the_wake_goes_to_the_thread_that_installed_the_hooks(monkeypatch: pytest.MonkeyPatch) -> None:
    user32, _monitor = _run(monkeypatch)
    assert user32.posted == [(4242, interrupt_win.WM_DRAIN)], user32.posted
