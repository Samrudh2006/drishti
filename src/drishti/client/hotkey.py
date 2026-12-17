"""Holding Ctrl+Alt+Space to talk.

Two parts, and the split matters:

* `HotkeyState` is the decision: which keys are down, whether the chord is
  complete, and when a hold starts and ends. It is fed key events and it calls
  back. It is pure, so the whole chord logic is tested without a keyboard.
* `KeyboardHook` is the Windows low-level keyboard hook that feeds it. It uses
  `WH_KEYBOARD_LL` and passes every event straight on (`CallNextHookEx`).

  It ignores two kinds of key event, and the second one has a cost worth stating.
  Events our own injector marked with `OUR_TAG` are ignored, so the agent typing
  cannot press its own hotkey. Events Windows marks as injected by anything at all
  are ignored too, which is what keeps a program on this machine from opening the
  microphone by injecting the chord: the chord is push to talk, and the audio goes
  to the recogniser, so who can complete it is a trust boundary, not a detail. The
  cost is that a remapped key, the on-screen keyboard and every key that arrives
  over Remote Desktop are marked the same way, so the hotkey does nothing in those
  setups. Those events are counted separately (`foreign`) rather than dropped in
  silence.

The hook never swallows a key: the user's Ctrl, Alt and Space still reach
whatever has focus. It only observes.
"""

from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass, field
from typing import Any, Callable

from drishti._win32 import OUR_TAG

VK_CONTROL = 0x11
VK_MENU = 0x12  # Alt
VK_SPACE = 0x20
VK_SHIFT = 0x10

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105

DllLoader = Callable[[str], Any]
_DLLS: dict[str, Any] = {}


class HOTKEYINPUT(ctypes.Structure):
    """The fields of KBDLLHOOKSTRUCT this module reads."""

    _fields_ = [
        ("vkCode", ctypes.c_uint32),
        ("scanCode", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


@dataclass
class HotkeyState:
    """Which keys are down, and whether the talk chord is being held."""

    on_start: Callable[[], None]
    on_end: Callable[[], None]
    keys: set[int] = field(default_factory=set)
    holding: bool = False
    started: int = 0
    ended: int = 0
    ignored: int = 0
    # Injected by something other than us: a remapped key, the on-screen keyboard, a
    # Remote Desktop session. Ignored like every injection, and counted apart so the
    # reason a hotkey did nothing can be seen instead of guessed.
    foreign: int = 0

    def chord(self) -> bool:
        return VK_CONTROL in self.keys and VK_MENU in self.keys and VK_SPACE in self.keys

    def key_down(self, vk: int) -> None:
        self.keys.add(vk)
        if not self.holding and self.chord():
            self.holding = True
            self.started += 1
            self.on_start()

    def key_up(self, vk: int) -> None:
        self.keys.discard(vk)
        if self.holding and not self.chord():
            self.holding = False
            self.ended += 1
            self.on_end()

    def reset(self) -> None:
        """Focus changed or the hook was re-armed: forget the held keys."""
        self.keys.clear()
        if self.holding:
            self.holding = False
            self.ended += 1
            self.on_end()

    def handle(self, vk: int, down: bool, *, injected: bool = False, ours: bool = True) -> bool:
        """One keyboard event. Returns whether it was ours to ignore."""
        if injected:
            # The agent's own injected keys must never trigger the hotkey, and neither
            # may another program's: the chord opens the microphone.
            self.ignored += 1
            if not ours:
                self.foreign += 1
            return True
        if down:
            self.key_down(vk)
        else:
            self.key_up(vk)
        return False


def _on_windows() -> bool:
    return sys.platform == "win32"


def _dll(name: str) -> Any:
    cached = _DLLS.get(name)
    if cached is not None:
        return cached
    if not _on_windows():
        raise RuntimeError(f"{name} is Windows-only")
    loader = getattr(ctypes, "WinDLL", None)
    if loader is None:
        raise RuntimeError(f"{name} needs a Windows ctypes build")
    _DLLS[name] = loader(name, use_last_error=True)
    return _DLLS[name]


class KeyboardHook:
    """A low-level keyboard hook that reports the talk chord and swallows nothing."""

    def __init__(self, state: HotkeyState, dlls: DllLoader | None = None) -> None:
        self.state = state
        self._dlls: DllLoader = dlls or _dll
        self._hook: Any = None
        self._proc: Any = None
        self.calls: list[str] = []

    def install(self) -> bool:
        if self._dlls is _dll and not _on_windows():
            return False
        user32 = self._dlls("user32")
        kernel32 = self._dlls("kernel32")
        prototype = getattr(ctypes, "WINFUNCTYPE", None) or ctypes.CFUNCTYPE
        HOOKPROC = prototype(ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t, ctypes.c_size_t)
        self._proc = HOOKPROC(self._callback)
        self._hook = user32.SetWindowsHookExW(
            WH_KEYBOARD_LL, self._proc, int(kernel32.GetModuleHandleW(None) or 0), 0
        )
        self.calls.append("install" if self._hook else "install_failed")
        return bool(self._hook)

    def _callback(self, code: int, wparam: int, lparam: int) -> int:
        try:
            if code >= 0:
                info = ctypes.cast(lparam, ctypes.POINTER(HOTKEYINPUT)).contents
                # Our own injections carry OUR_TAG, which is the precise mark. The
                # LLKHF_INJECTED flag is the blunt one: it is set for any program's
                # injected keys, including every key that arrives over Remote Desktop.
                # Both are ignored here, and `foreign` counts the second kind so a
                # hotkey that does nothing in an RDP or remapped-key setup can be seen
                # in the counters instead of being guessed at.
                ours = int(info.dwExtraInfo) == OUR_TAG
                injected = ours or bool(info.flags & 0x10)  # LLKHF_INJECTED
                down = wparam in (WM_KEYDOWN, WM_SYSKEYDOWN)
                if wparam in (WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP):
                    self.state.handle(int(info.vkCode), down, injected=injected, ours=ours)
        except Exception:
            pass
        # Always pass the key on: the user's Ctrl, Alt and Space keep working.
        return int(self._dlls("user32").CallNextHookEx(self._hook, code, wparam, lparam) or 0)

    def uninstall(self) -> None:
        if self._hook:
            try:
                self._dlls("user32").UnhookWindowsHookEx(self._hook)
            finally:
                self._hook = None
                self.calls.append("uninstall")


def make_hotkey(on_start: Callable[[], None], on_end: Callable[[], None]) -> HotkeyState:
    return HotkeyState(on_start=on_start, on_end=on_end)
