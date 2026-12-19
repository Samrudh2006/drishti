"""Holding Ctrl+Alt+Space: the chord logic, and the hook that feeds it."""

from __future__ import annotations

import sys
from typing import Any

import pytest

from drishti.client.hotkey import (
    VK_CONTROL,
    VK_MENU,
    VK_SPACE,
    HotkeyState,
    KeyboardHook,
    make_hotkey,
)


class Recorder:
    def __init__(self) -> None:
        self.events: list[str] = []

    def start(self) -> None:
        self.events.append("start")

    def end(self) -> None:
        self.events.append("end")


def state() -> tuple[HotkeyState, Recorder]:
    rec = Recorder()
    return make_hotkey(rec.start, rec.end), rec


def test_the_chord_starts_a_hold_once_all_three_keys_are_down() -> None:
    hot, rec = state()
    hot.key_down(VK_CONTROL)
    hot.key_down(VK_MENU)
    assert hot.holding is False
    hot.key_down(VK_SPACE)
    assert hot.holding is True
    assert rec.events == ["start"]


def test_the_hold_ends_when_any_key_comes_up() -> None:
    hot, rec = state()
    for vk in (VK_CONTROL, VK_MENU, VK_SPACE):
        hot.key_down(vk)
    hot.key_up(VK_SPACE)
    assert hot.holding is False
    assert rec.events == ["start", "end"]


def test_releasing_an_unrelated_key_does_not_end_the_hold() -> None:
    hot, rec = state()
    for vk in (VK_CONTROL, VK_MENU, VK_SPACE):
        hot.key_down(vk)
    hot.key_up(0x41)  # the letter A
    assert hot.holding is True
    assert rec.events == ["start"]


def test_pressing_the_chord_twice_is_two_holds_not_one() -> None:
    hot, rec = state()
    for _ in range(2):
        for vk in (VK_CONTROL, VK_MENU, VK_SPACE):
            hot.key_down(vk)
        hot.key_up(VK_SPACE)
    assert hot.started == 2 and hot.ended == 2
    assert rec.events == ["start", "end", "start", "end"]


def test_injected_keys_never_trigger_the_hotkey() -> None:
    hot, rec = state()
    for vk in (VK_CONTROL, VK_MENU, VK_SPACE):
        assert hot.handle(vk, True, injected=True) is True
    assert hot.holding is False
    assert rec.events == []
    assert hot.ignored == 3


def test_a_real_key_is_not_ignored() -> None:
    hot, _ = state()
    assert hot.handle(VK_SPACE, True) is False


def test_reset_ends_a_hold_that_is_in_progress() -> None:
    hot, rec = state()
    for vk in (VK_CONTROL, VK_MENU, VK_SPACE):
        hot.key_down(vk)
    hot.reset()
    assert hot.holding is False
    assert rec.events == ["start", "end"]


def test_reset_without_a_hold_does_nothing() -> None:
    hot, rec = state()
    hot.reset()
    assert rec.events == []


def test_the_hook_cannot_install_without_windows() -> None:
    if sys.platform == "win32":
        pytest.skip("a Windows box has the DLLs")
    hot, _ = state()
    assert KeyboardHook(hot).install() is False


class FakeUser32:
    def __init__(self) -> None:
        self.hook = 99
        self.calls: list[str] = []
        self.next_hook_result: int = 0

    def SetWindowsHookExW(self, kind: int, proc: Any, module: int, thread: int) -> int:
        self.calls.append(f"set:{kind}")
        return self.next_hook_result

    def CallNextHookEx(self, hook: Any, code: int, wparam: Any, lparam: Any) -> int:
        self.calls.append("next")
        return 0

    def UnhookWindowsHookEx(self, hook: int) -> int:
        self.calls.append("unhook")
        return 1

    def GetModuleHandleW(self, name: Any) -> int:
        return 0


def test_the_hook_installs_and_uninstalls_with_the_right_kind() -> None:
    hot, _ = state()
    user32 = FakeUser32()
    hook = KeyboardHook(hot, dlls=lambda name: user32)
    assert hook.install() is False  # no hook handle came back
    user32.next_hook_result = 77
    assert hook.install() is True
    hook.uninstall()
    assert "set:13" in user32.calls  # WH_KEYBOARD_LL
    assert "unhook" in user32.calls


def test_the_callback_passes_every_key_on() -> None:
    hot, _ = state()
    user32 = FakeUser32()
    hook = KeyboardHook(hot, dlls=lambda name: user32)
    hook.install()
    from drishti.client.hotkey import HOTKEYINPUT
    import ctypes

    info = HOTKEYINPUT(vkCode=VK_SPACE, scanCode=0, flags=0, time=0, dwExtraInfo=0)
    hook._callback(0, 0x0100, ctypes.addressof(info))
    hook.drain()
    assert "next" in user32.calls


def test_the_hook_procedure_alone_changes_nothing() -> None:
    """The chord is decided by the pump's drain, not inside the hook procedure.

    A low-level hook runs inside the system's input path on every key on the machine, so
    nothing that follows from a key may happen there. The procedure appends and returns;
    `drain` is what turns the append into a press.
    """
    import ctypes

    from drishti.client.hotkey import HOTKEYINPUT

    hot, rec = state()
    user32 = FakeUser32()
    hook = KeyboardHook(hot, dlls=lambda name: user32)
    hook.install()
    for vk in (VK_CONTROL, VK_MENU, VK_SPACE):
        info = HOTKEYINPUT(vkCode=vk, scanCode=0, flags=0, time=0, dwExtraInfo=0)
        hook._callback(0, 0x0100, ctypes.addressof(info))
    assert rec.events == [], "the hook procedure pressed the chord inside the input path"
    assert hot.keys == set()
    assert hook.drain() == 3
    assert rec.events == ["start"], rec.events


def test_the_callback_ignores_our_own_injected_keys() -> None:
    import ctypes

    from drishti.client.hotkey import HOTKEYINPUT
    from drishti._win32 import OUR_TAG

    hot, rec = state()
    user32 = FakeUser32()
    hook = KeyboardHook(hot, dlls=lambda name: user32)
    hook.install()
    for vk in (VK_CONTROL, VK_MENU, VK_SPACE):
        info = HOTKEYINPUT(vkCode=vk, scanCode=0, flags=0, time=0, dwExtraInfo=OUR_TAG)
        hook._callback(0, 0x0100, ctypes.addressof(info))
        hook.drain()
    hook.drain()
    assert rec.events == []
    assert hot.ignored == 3


def test_a_key_injected_by_another_program_is_ignored_and_counted() -> None:
    """A remapped key, the on-screen keyboard, or a key over Remote Desktop.

    Windows marks all of those LLKHF_INJECTED, so the chord cannot tell them from a
    program that injects the chord to open the microphone. They are ignored like any
    injection, and counted apart so a hotkey that does nothing in one of those setups
    can be seen instead of guessed at.
    """
    import ctypes

    from drishti.client.hotkey import HOTKEYINPUT

    hot, rec = state()
    user32 = FakeUser32()
    hook = KeyboardHook(hot, dlls=lambda name: user32)
    hook.install()
    for vk in (VK_CONTROL, VK_MENU, VK_SPACE):
        info = HOTKEYINPUT(vkCode=vk, scanCode=0, flags=0x10, time=0, dwExtraInfo=0)
        hook._callback(0, 0x0100, ctypes.addressof(info))
        hook.drain()
    hook.drain()
    assert rec.events == []
    assert hot.ignored == 3
    assert hot.foreign == 3, (
        "an injected key that is not ours was dropped without being counted, so a person on "
        f"Remote Desktop or a remapped key has no way to see why the hotkey does nothing (foreign={hot.foreign})"
    )


def test_a_physical_key_is_not_counted_as_foreign() -> None:
    """The guard: the person's own keyboard is not foreign and still works."""
    import ctypes

    from drishti.client.hotkey import HOTKEYINPUT

    hot, rec = state()
    user32 = FakeUser32()
    hook = KeyboardHook(hot, dlls=lambda name: user32)
    hook.install()
    for vk in (VK_CONTROL, VK_MENU, VK_SPACE):
        info = HOTKEYINPUT(vkCode=vk, scanCode=0, flags=0, time=0, dwExtraInfo=0)
        hook._callback(0, 0x0100, ctypes.addressof(info))
        hook.drain()
    hook.drain()
    assert rec.events == ["start"]
    assert hot.foreign == 0
    assert hot.ignored == 0


def test_our_own_injected_key_is_ignored_even_with_the_injected_flag() -> None:
    """The guard: our tag still wins, with or without LLKHF_INJECTED."""
    import ctypes

    from drishti._win32 import OUR_TAG
    from drishti.client.hotkey import HOTKEYINPUT

    hot, rec = state()
    user32 = FakeUser32()
    hook = KeyboardHook(hot, dlls=lambda name: user32)
    hook.install()
    for vk in (VK_CONTROL, VK_MENU, VK_SPACE):
        info = HOTKEYINPUT(vkCode=vk, scanCode=0, flags=0x10, time=0, dwExtraInfo=OUR_TAG)
        hook._callback(0, 0x0100, ctypes.addressof(info))
        hook.drain()
    hook.drain()
    assert rec.events == []
    assert hot.ignored == 3
    assert hot.foreign == 0
