"""The chord opens the panel and closes it, and the hook never outlives its pump.

What is proven here, and what is not: everything below the hook. The chord's state
machine, the toggle, the install and the uninstall, and the rule for what a dismissal does
- all with a fake DLL, on a box with no Windows. Whether a real `WH_KEYBOARD_LL` callback
arrives while another application holds focus is a fact about Windows, and the runner step
(`scripts/ci/panel_toggle_check.py`) is the only thing that can answer it.

The failure this file is written against: a low-level hook installed on a thread with no
message pump is installed and never called - the same shape as a panel that is painted and
deaf - and a hook that outlives its pump is a callback into a thread that no longer exists.
"""

from __future__ import annotations

from typing import Any

from drishti.client.hotkey import VK_CONTROL, VK_MENU, VK_SPACE, HotkeyHook, make_hotkey
from drishti.client import __main__ as entry


class FakeUser32:
    def __init__(self) -> None:
        self.hook: Any = "handle"
        self.posted: list[tuple[int, int]] = []
        self.pumped = 0
        self.unhooked = 0
        self.foreground: list[int] = []

    # the hook itself
    def SetWindowsHookExW(self, *_args: Any) -> Any:
        return self.hook

    def UnhookWindowsHookEx(self, _hook: Any) -> int:
        self.unhooked += 1
        return 1

    def CallNextHookEx(self, *_args: Any) -> int:
        return 0

    # the pump
    def PeekMessageW(self, *_args: Any) -> int:
        return 0

    def GetMessageW(self, *_args: Any) -> int:
        self.pumped += 1
        return 0  # WM_QUIT at once: the pump ends, and the hook must go with it

    def TranslateMessage(self, *_args: Any) -> int:
        return 0

    def DispatchMessageW(self, *_args: Any) -> int:
        return 0

    def PostThreadMessageW(self, thread: int, message: int, _w: Any, _l: Any) -> int:
        self.posted.append((thread, message))
        return 1


class FakeKernel:
    def GetModuleHandleW(self, _name: Any) -> int:
        return 1234

    def GetCurrentThreadId(self) -> int:
        return 4242


class InlineThread:
    """Runs the pump on the calling thread: the test does not need a second one."""

    def __init__(self, target: Any, **_kwargs: Any) -> None:
        self._target = target

    def start(self) -> None:
        self._target()

    def join(self, _timeout: float | None = None) -> None:
        return None


def _hook() -> tuple[HotkeyHook, FakeUser32]:
    user32 = FakeUser32()
    dlls = lambda name: user32 if name == "user32" else FakeKernel()  # noqa: E731
    fired: list[str] = []
    state = make_hotkey(lambda: fired.append("press"), lambda: fired.append("release"))
    hook = HotkeyHook(state, dlls=dlls, thread_factory=InlineThread)
    hook.fired = fired  # type: ignore[attr-defined]
    return hook, user32


def test_the_hook_is_installed_on_a_thread_that_pumps_and_removed_when_the_pump_ends() -> None:
    hook, user32 = _hook()

    hook.start()
    # The pump ran to completion here (the fake thread is synchronous), so the hook was
    # installed and then removed as the pump ended: a hook that outlives its pump is the
    # one failure worse than the bug being fixed.
    assert "unhook" in hook.calls, hook.calls
    assert user32.pumped == 1
    assert user32.unhooked == 1, "the hook was left installed after its pump ended"
    assert hook.installed is False, "the hook still claims to be installed"


def test_the_chord_fires_once_per_press() -> None:
    hook, _ = _hook()
    state = hook.state

    state.handle(VK_CONTROL, True)
    state.handle(VK_MENU, True)
    state.handle(VK_SPACE, True)
    state.handle(VK_SPACE, True)  # a key held down repeats; the press is one press
    state.handle(VK_SPACE, False)
    state.handle(VK_SPACE, True)

    assert hook.fired == ["press", "release", "press"], hook.fired  # type: ignore[attr-defined]


def test_a_key_the_agent_injected_cannot_press_its_own_chord() -> None:
    hook, _ = _hook()
    state = hook.state

    state.handle(VK_CONTROL, True)
    state.handle(VK_MENU, True)
    state.handle(VK_SPACE, True, injected=True)

    assert hook.fired == [], "an injected chord opened the panel"  # type: ignore[attr-defined]


class Panel:
    def __init__(self) -> None:
        self.shown: list[bool] = []
        self.model_ready = True

    def hide(self) -> None:
        self.shown.append(False)

    def show(self, *, model_ready: bool = False) -> "Panel":
        self.model_ready = model_ready
        self.shown.append(True)
        return self


def test_the_chord_opens_the_panel_and_closes_it_again() -> None:
    panel = Panel()
    shown = [True]

    entry._toggle(panel, shown)
    entry._toggle(panel, shown)

    assert panel.shown == [False, True], panel.shown
    assert shown == [True]


def test_a_dismissal_keeps_the_client_alive_when_the_chord_can_call_it_back() -> None:
    stopped: list[str] = []

    class Hook:
        installed = True

        def stop(self) -> None:
            stopped.append("stopped")

    entry._dismissed(Panel(), Hook())

    assert stopped == ["stopped"], "the hook was left installed on the dismissal path"


def test_a_dismissal_without_a_chord_closes_the_client() -> None:
    """There is no way back to a hidden panel without the chord, so the client leaves."""
    import os

    class Hook:
        installed = False

        def stop(self) -> None:
            return None

    called: list[int] = []
    original = os._exit
    os._exit = lambda code: called.append(code)  # type: ignore[assignment]
    try:
        entry._dismissed(Panel(), Hook())
    finally:
        os._exit = original

    assert called == [0], "the client stayed alive with no way to bring the panel back"
