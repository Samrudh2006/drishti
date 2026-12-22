"""When Windows refuses the keyboard hook, Windows' own hotkey is the way in.

A hook is the only thing that can see a double tap and a release, and it is also the thing
security software blocks. On a machine that blocks it the product used to have no keyboard
route at all: the chord and the double tap are both read by that one hook, so the pill was
the only way to summon it. `RegisterHotKey` needs no hook and is not refused by the same
policy, so the chord is registered there instead - Windows takes the combination, and the
release is polled because Windows sends nothing when the keys come up.

These tests drive the real `HotkeyHook` with a faked desktop, so they run anywhere.
"""

from __future__ import annotations

import threading
import time
from typing import Any


from drishti.client.hotkey import (
    HOTKEY_ID,
    PRESETS,
    VK_SPACE,
    HotkeyHook,
    WM_HOTKEY,
    make_hotkey,
)


class User32:
    """A desktop that refuses the hook, and answers everything after it as told."""

    def __init__(self, *, register: bool = True, held_polls: int = 1) -> None:
        self.register = register
        self.held_polls = held_polls
        # The pump waits here until the test has looked at the state it produced, the way a
        # real pump waits for the next key.
        self.gate = threading.Event()
        self.registered: list[tuple[Any, ...]] = []
        self.unregistered: list[int] = []
        self.hook_attempts = 0
        self.quits = 0
        self.polls = 0

    # the hook: refused, which is the whole premise
    def SetWindowsHookExW(self, *_args: Any) -> int:  # noqa: N802
        self.hook_attempts += 1
        return 0

    def CallNextHookEx(self, *_args: Any) -> int:  # noqa: N802
        return 0

    # the pump: one WM_HOTKEY, then the quit that ends the thread
    def PeekMessageW(self, *_args: Any) -> int:  # noqa: N802
        return 0

    def GetMessageW(self, msg: Any, *_args: Any) -> int:  # noqa: N802
        if not self.quits:
            self.quits += 1
            msg._obj.message = WM_HOTKEY
            return 1
        self.gate.wait(5.0)
        return 0

    def TranslateMessage(self, *_args: Any) -> int:  # noqa: N802
        return 0

    def DispatchMessageW(self, *_args: Any) -> int:  # noqa: N802
        return 0

    # the hotkey
    def RegisterHotKey(self, window: Any, ident: int, mods: int, key: int) -> int:  # noqa: N802
        self.registered.append((window, ident, mods, key))
        return 1 if self.register else 0

    def UnregisterHotKey(self, window: Any, ident: int) -> int:  # noqa: N802
        self.unregistered.append(ident)
        return 1

    def GetAsyncKeyState(self, key: int) -> int:  # noqa: N802
        # Down for `held_polls` reads, then up: the release Windows never sends.
        self.polls += 1
        return 0x8000 if self.polls <= self.held_polls else 0


class Kernel32:
    def GetCurrentThreadId(self) -> int:  # noqa: N802
        return 7

    def GetModuleHandleW(self, _name: Any) -> int:  # noqa: N802
        return 0


def a_hook(user32: User32, *, hotkey: str = "ctrl+alt+space") -> tuple[HotkeyHook, list[str]]:
    said: list[str] = []
    state = make_hotkey(lambda: said.append("start"), lambda: said.append("end"), hotkey=hotkey)
    # A real thread, so `start` returns once the route exists and the pump keeps running the
    # way it does in the client. The fake desktop is what makes it safe anywhere.
    hook = HotkeyHook(state, dlls=lambda name: user32 if name == "user32" else Kernel32())
    return hook, said


def until(condition: Any, seconds: float = 3.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return condition()


def test_a_refused_hook_registers_the_chord_and_the_chord_still_works() -> None:
    user32 = User32()
    hook, said = a_hook(user32)
    assert hook.start() is True, hook.error
    assert user32.hook_attempts == 1, "the hook was not even tried"
    assert user32.registered == [(None, HOTKEY_ID, 0x0002 | 0x0001, VK_SPACE)], user32.registered
    assert hook.route == "registerhotkey"
    assert hook.installed is True
    # The pump saw one WM_HOTKEY and one release: the microphone opened and closed through
    # the same state the hook drives.
    assert until(lambda: said == ["start", "end"]), said
    assert hook.state.started == 1 and hook.state.ended == 1
    # The reason the hook was refused is kept, so the card can carry the number.
    assert "keyboard hook could not be installed" in hook.error, hook.error
    user32.gate.set()
    hook.stop()


def test_the_registration_is_given_back_when_the_thread_ends() -> None:
    user32 = User32()
    hook, _said = a_hook(user32)
    hook.start()
    user32.gate.set()
    hook.stop()
    assert user32.unregistered == [HOTKEY_ID], "the combination stayed registered"


def test_a_double_tap_gets_the_shipped_chord_because_it_cannot_be_registered() -> None:
    """Two presses of an ordinary key are not a combination Windows can hold for us."""
    user32 = User32()
    hook, said = a_hook(user32, hotkey="double-ctrl")
    assert hook.start() is True, hook.error
    assert user32.registered == [(None, HOTKEY_ID, 0x0002 | 0x0001, VK_SPACE)], user32.registered
    assert hook.live_hotkey.name == PRESETS["ctrl+alt+space"].name
    assert hook.live_hotkey.name != "double-ctrl", "the card would draw the tap that cannot work"
    assert until(lambda: said == ["start", "end"]), said
    user32.gate.set()
    hook.stop()


def test_a_registration_that_is_also_refused_leaves_no_way_in_and_says_both() -> None:
    user32 = User32(register=False)
    hook, said = a_hook(user32)
    assert hook.start() is False
    assert hook.installed is False
    assert hook.route == ""
    assert "Windows' own hotkey could not be registered either" in hook.error, hook.error
    assert said == [], "a hotkey that was never registered opened the microphone"


def test_the_forced_refusal_takes_the_same_path_without_calling_windows(monkeypatch: Any) -> None:
    """`DRISHTI_FORCE_HOOK_REFUSED=1` is how a runner proves this path before a person does.

    No hosted runner refuses a keyboard hook, so without the flag the fallback would first
    run on somebody's machine. With it the hook is not even attempted, and everything after
    the refusal is the real code.
    """
    monkeypatch.setenv("DRISHTI_FORCE_HOOK_REFUSED", "1")
    user32 = User32()
    hook, said = a_hook(user32)
    assert hook.start() is True, hook.error
    assert user32.hook_attempts == 0, "the flag still called SetWindowsHookExW"
    assert hook.route == "registerhotkey"
    # The hook object records the refusal it was handed, which is what a log reads.
    assert "install_forced_refused" in hook._hook.calls, hook._hook.calls
    assert user32.registered == [(None, HOTKEY_ID, 0x0002 | 0x0001, VK_SPACE)], user32.registered
    assert until(lambda: said == ["start", "end"]), said
    user32.gate.set()
    hook.stop()


def test_the_hold_ends_when_the_key_comes_up_not_before() -> None:
    """A release is polled, and the microphone stays open for as long as the key is down."""
    user32 = User32(held_polls=3)
    hook, said = a_hook(user32)
    hook.start()
    assert until(lambda: said == ["start", "end"]), said
    assert user32.polls >= 3, user32.polls
    user32.gate.set()
    hook.stop()
