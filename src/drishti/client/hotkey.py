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
import threading
from ctypes import wintypes
from dataclasses import dataclass, field
from typing import Any, Callable

from drishti._win32 import OUR_TAG

VK_CONTROL = 0x11
VK_MENU = 0x12  # Alt
VK_SPACE = 0x20
VK_SHIFT = 0x10

WH_KEYBOARD_LL = 13
WM_QUIT = 0x0012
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
    # Remote Desktop session. Ignored like every injection unless the person has said
    # otherwise, and counted apart so the reason a hotkey did nothing can be seen
    # instead of guessed.
    foreign: int = 0
    # `--allow-injected-chord`: accept a chord that arrived injected. Off by default,
    # because accepting it means any program on this machine can open the microphone.
    allow_injected: bool = False
    # Accepted injections, so a run with the opt-in on can say the chord came from there.
    accepted_injected: int = 0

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
        """One keyboard event. Returns whether it was ours to ignore.

        Injected keys are ignored because the chord opens the microphone, and a program
        that can inject keys could otherwise open it. Remote Desktop and remapping tools
        deliver every key as injected, so those setups have no chord at all unless the
        person turns that off with `allow_injected` - a decision they make, with the cost
        in the flag's own help, rather than one made for them either way.
        """
        if injected:
            if ours:
                # The agent's own injected keys are never the person at the keyboard,
                # whatever the setting says.
                self.ignored += 1
                return True
            if not self.allow_injected:
                self.ignored += 1
                self.foreign += 1
                return True
            self.accepted_injected += 1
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


def make_hotkey(
    on_start: Callable[[], None], on_end: Callable[[], None], *, allow_injected: bool = False
) -> HotkeyState:
    return HotkeyState(on_start=on_start, on_end=on_end, allow_injected=allow_injected)


def chord_unreachable(state: HotkeyState) -> str | None:
    """What to say when the chord cannot fire where this person is working.

    Remote Desktop, a remapping tool and the on-screen keyboard all deliver keys marked
    as injected, and an injected chord is ignored because it opens the microphone. When
    that is what happened the counters say so, and the person is told the way back that
    does work instead of being left pressing a chord that is never going to fire.
    """
    if state.started or state.accepted_injected or not state.foreign:
        return None
    return (
        f"the Ctrl Alt Space chord has not fired: {state.foreign} key events arrived injected "
        "(Remote Desktop, a remapping tool or an on-screen keyboard), and an injected chord is "
        "ignored because it opens the microphone. Press the Drishti icon instead, or start the "
        "client with --allow-injected-chord if you trust everything on this machine."
    )


class HotkeyHook:
    """The chord installed on a thread of its own, with a real message pump.

    A low-level keyboard hook is delivered to the thread that installed it, and that
    thread has to be pumping: `GetMessageW` is what hands the callback its events. Calling
    `KeyboardHook.install()` on the client's own thread would install a hook that is never
    called - installed, and deaf - which is the same shape of failure as a panel that is
    painted and deaf. So the hook gets a thread whose only job is the pump, and it is
    taken down through `WM_QUIT` rather than by abandoning the thread.

    `installed` is the truth about the hook, not about the thread: it is set only after
    `SetWindowsHookExW` answered with a handle, and cleared the moment the hook is
    removed - including when the pump ends for any reason, because a hook that outlives
    its pump is a callback into a thread that no longer exists.
    """

    def __init__(
        self,
        state: HotkeyState,
        dlls: DllLoader | None = None,
        thread_factory: Callable[..., Any] | None = None,
    ) -> None:
        self.state = state
        self._dlls: DllLoader = dlls or _dll
        self._thread_factory = thread_factory or threading.Thread
        self._hook = KeyboardHook(state, dlls=self._dlls)
        self._thread: Any = None
        self._thread_id = 0
        self._ready = threading.Event()
        self.installed = False
        self.error = ""
        self.calls: list[str] = []

    def start(self, timeout: float = 2.0) -> bool:
        """Install the hook on its own thread. False, with `error`, when it cannot be."""
        if self._dlls is _dll and not _on_windows():
            self.error = "the hotkey needs Windows"
            return False
        self._thread = self._thread_factory(target=self._run, name="drishti-hotkey", daemon=True)
        self._thread.start()
        self._ready.wait(timeout)
        if not self.installed and not self.error:
            self.error = "the hotkey thread did not start in time"
        self.calls.append("start" if self.installed else "start_failed")
        return self.installed

    def _run(self) -> None:
        user32 = self._dlls("user32")
        kernel32 = self._dlls("kernel32")
        msg = wintypes.MSG()
        try:
            # This thread's queue has to exist before anything can post WM_QUIT to it.
            user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
            self._thread_id = int(kernel32.GetCurrentThreadId())
            self.installed = bool(self._hook.install())
            if not self.installed:
                self.error = "the keyboard hook could not be installed"
                return
            self._ready.set()
            while True:
                got = int(user32.GetMessageW(ctypes.byref(msg), None, 0, 0))
                if got in (0, -1):  # WM_QUIT, or the queue failed
                    return
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:  # a DLL that is not there, or a thread that was torn down
            self.error = f"the hotkey hook failed ({type(exc).__name__}: {exc})"
        finally:
            # The hook goes with the pump, whatever ended it.
            self.installed = False
            self._ready.set()
            try:
                self._hook.uninstall()
            except Exception:
                pass
            self.calls.append("unhook")

    def stop(self, timeout: float = 1.0) -> None:
        """Take the hook down: quit the pump, join the thread, and say what happened."""
        if self._thread_id:
            try:
                self._dlls("user32").PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass
        if self._thread is not None:
            try:
                self._thread.join(timeout)
            except RuntimeError:  # joining from the hook thread itself
                pass
        self.installed = False
        self.calls.append("stop")
