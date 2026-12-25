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

The procedure itself does nothing with what it sees. A low-level hook runs inside the
system's input path, on every key on the machine: a fault in there takes the process
down, and a slow callback stalls input for every application. So the procedure copies the
fields out of the struct, appends them, posts a thread message to wake the pump, and
returns the pass-through. The chord is decided and the panel opened by the pump's drain,
after Windows has the machine back.
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from collections import deque
from ctypes import wintypes
from dataclasses import dataclass, field
from typing import Any, Callable

from drishti._win32 import OUR_TAG
from drishti import win_signatures

VK_CONTROL = 0x11
VK_MENU = 0x12  # Alt
VK_SPACE = 0x20
VK_SHIFT = 0x10

# A double tap: how far apart the two presses may be, and how long one press may last
# before it is a hold rather than a tap. A person's quick double press is about 150 ms
# apart; 300 is loose enough for a slow one and short enough that two separate taps in
# ordinary work do not fire it.
DOUBLE_TAP_S = 0.3
TAP_MAX_S = 0.4


@dataclass(frozen=True)
class Hotkey:
    """One way to call the agent: the keys, and how they have to be pressed.

    `kind` is the whole difference. A chord is held - the microphone is open while the
    keys are down - and it is what Windows' own hotkey mechanism can carry. A double tap
    cannot be held and cannot be registered with Windows at all: it is detected by the
    hook below, and it toggles, because there is nothing to hold.
    """

    name: str
    label: str
    kind: str  # "chord" | "double-tap"
    keys: tuple[int, ...] = ()


PRESETS: dict[str, Hotkey] = {
    "ctrl+alt+space": Hotkey(
        name="ctrl+alt+space",
        label="Ctrl + Alt + Space: hold the three keys while you talk",
        kind="chord",
        keys=(VK_CONTROL, VK_MENU, VK_SPACE),
    ),
    # The one that feels like a single button, and the reason it is a double tap: Windows
    # will not give a global hotkey a single key, and every two-key combination worth
    # having is already someone's - Ctrl+Space is the IME toggle and an editor's
    # completion, Alt+Space is the window menu, Win+Space switches keyboard layout.
    "double-ctrl": Hotkey(
        name="double-ctrl",
        label="Double-tap Ctrl: tap it twice to start, twice again to send",
        kind="double-tap",
        keys=(VK_CONTROL,),
    ),
}
DEFAULT_HOTKEY = "ctrl+alt+space"

WH_KEYBOARD_LL = 13
WM_QUIT = 0x0012
# Windows' own hotkey: the way in that needs no hook at all. WM_HOTKEY arrives once, when
# the combination goes down; there is no message when it comes up, so a hold is polled.
WM_HOTKEY = 0x0312
HOTKEY_ID = 0xB1
_MODIFIERS = {VK_CONTROL: 0x0002, VK_MENU: 0x0001, VK_SHIFT: 0x0004}
# A hold ends when the key comes up; this is the ceiling, so a key that never reports up
# cannot keep the pump inside one press for ever. Five minutes is longer than anybody talks
# in one sentence.
MAX_HOLD_S = 300.0
HOLD_POLL_S = 0.02

# Our own thread message: the wake that brings the pump out of GetMessageW so it can
# drain what the hook procedure collected. Nothing Windows interprets.
WM_DRAIN = 0x8000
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
    """Which keys are down, and whether the microphone is open because of them."""

    on_start: Callable[[], None]
    on_end: Callable[[], None]
    # The hotkey this person chose. The default is the chord that has always shipped,
    # which is the one combination this build knows is free on Windows.
    hotkey: Hotkey = PRESETS[DEFAULT_HOTKEY]
    # Where "now" comes from, so a test can drive the tap window instead of sleeping.
    clock: Callable[[], float] = time.monotonic
    keys: set[int] = field(default_factory=set)
    holding: bool = False
    # A double tap, tracked across events: when the Ctrl press being watched started,
    # whether anything else was pressed while it was down (which makes it a shortcut and
    # not a tap), and when the last clean tap ended.
    tap_started: float | None = None
    tap_clean: bool = True
    last_tap: float | None = None
    taps: int = 0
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
        return all(key in self.keys for key in self.hotkey.keys)

    def key_down(self, vk: int) -> None:
        if vk in self.keys:  # auto-repeat is not a second press
            return
        self.keys.add(vk)
        if self.hotkey.kind == "double-tap":
            self._tap_down(vk)
            return
        if not self.holding and self.chord():
            self.holding = True
            self.started += 1
            self.on_start()

    def key_up(self, vk: int) -> None:
        self.keys.discard(vk)
        if self.hotkey.kind == "double-tap":
            self._tap_up(vk)
            return
        if self.holding and not self.chord():
            self.holding = False
            self.ended += 1
            self.on_end()

    # ------------------------------------------------------------- a double tap
    def _tap_down(self, vk: int) -> None:
        """One key went down: a tap starts here, and a second tap fires the hotkey.

        Nothing else may be pressed between the two: a Ctrl press with another key while
        it is down is a shortcut (Ctrl+C), and firing the microphone in the middle of
        somebody's editing is the failure this rule exists to prevent.
        """
        now = self.clock()
        if vk != self.hotkey.keys[0]:
            self.tap_clean = False
            return
        self.tap_started = now
        self.tap_clean = True
        last = self.last_tap
        if last is not None and 0.0 <= now - last <= DOUBLE_TAP_S:
            self.last_tap = None
            self._toggle()

    def _tap_up(self, vk: int) -> None:
        if vk != self.hotkey.keys[0] or self.tap_started is None:
            return
        now = self.clock()
        held = now - self.tap_started
        self.last_tap = now if (self.tap_clean and 0.0 <= held <= TAP_MAX_S) else None
        self.tap_started = None
        self.tap_clean = True

    def _toggle(self) -> None:
        """A double tap: start talking, or send what was said."""
        self.taps += 1
        if self.holding:
            self.holding = False
            self.ended += 1
            self.on_end()
            return
        self.holding = True
        self.started += 1
        self.on_start()

    def reset(self) -> None:
        """Focus changed or the hook was re-armed: forget the held keys and any tap."""
        self.keys.clear()
        self.tap_started = None
        self.last_tap = None
        self.tap_clean = True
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
    dll = loader(name, use_last_error=True)
    win_signatures.declare(dll, name)
    _DLLS[name] = dll
    return dll


class KeyboardHook:
    """A low-level keyboard hook that reports the talk chord and swallows nothing."""

    def __init__(self, state: HotkeyState, dlls: DllLoader | None = None) -> None:
        self.state = state
        self._dlls: DllLoader = dlls or _dll
        self._hook: Any = None
        self._proc: Any = None
        self.calls: list[str] = []
        # What the hook procedure saw, and nothing else: it appends here and returns, and
        # `drain` turns them into key events off the input path.
        self._pending: deque[tuple[int, bool, bool, bool]] = deque()
        self._thread_id = 0
        # Held on the object rather than looked up per key: a hook procedure calls two
        # functions and both are these.
        self._next_hook: Any = None
        self._post_wake: Any = None
        # Set when Windows refuses the hook, so the reason travels with the failure.
        self.last_error = 0

    def install(self) -> bool:
        if self._dlls is _dll and not _on_windows():
            return False
        if os.environ.get("DRISHTI_FORCE_HOOK_REFUSED") == "1":
            # Evidence only, like DRISHTI_PILL_CAPTURABLE: no hosted runner refuses a
            # keyboard hook, so the fallback that keeps the product summonable on a machine
            # that does would never run before a person's machine runs it. Nothing in the
            # product sets this; scripts/ci/hotkey_fallback_check.py does, and everything
            # after the refusal is real.
            self.calls.append("install_forced_refused")
            self.last_error = 5
            return False
        user32 = self._dlls("user32")
        kernel32 = self._dlls("kernel32")
        prototype = getattr(ctypes, "WINFUNCTYPE", None) or ctypes.CFUNCTYPE
        HOOKPROC = prototype(ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t, ctypes.c_size_t)
        self._proc = HOOKPROC(self._callback)
        # The thread the pump runs on is the thread a hook is delivered to, so it is the
        # thread the wake goes to. Recorded here, at install time, because the procedure
        # cannot ask for it.
        self._thread_id = int(getattr(kernel32, "GetCurrentThreadId", lambda: 0)() or 0)
        self._next_hook = user32.CallNextHookEx
        wake = getattr(user32, "PostThreadMessageW", None)
        self._post_wake = wake if wake is not None else _no_wake
        self._hook = user32.SetWindowsHookExW(
            WH_KEYBOARD_LL, self._proc, int(kernel32.GetModuleHandleW(None) or 0), 0
        )
        self.calls.append("install" if self._hook else "install_failed")
        if not self._hook:
            # The code is the whole answer to "why does pressing the chord do nothing": a
            # hook that Windows refused is a product that has no way in, and the number is
            # the difference between a policy on this machine and a bug of ours.
            self.last_error = int(getattr(ctypes, "get_last_error", lambda: 0)() or 0)
        return bool(self._hook)

    def _callback(self, code: int, wparam: int, lparam: int) -> int:
        """The hook procedure: copy the event out and return, nothing else.

        Every question about the event is answered by `drain` on the pump thread. The
        fields are copied here because the struct native code handed over is only valid
        inside this call.
        """
        if code >= 0:
            try:
                info = ctypes.cast(lparam, ctypes.POINTER(HOTKEYINPUT)).contents
                if wparam in (WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP):
                    # Our own injections carry OUR_TAG, which is the precise mark. The
                    # LLKHF_INJECTED flag is the blunt one: it is set for any program's
                    # injected keys, including every key that arrives over Remote Desktop.
                    # Both are kept, so `foreign` can count the second kind and a hotkey
                    # that does nothing in an RDP or remapped-key setup can be seen in the
                    # counters instead of being guessed at.
                    ours = int(info.dwExtraInfo) == OUR_TAG
                    injected = ours or bool(info.flags & 0x10)  # LLKHF_INJECTED
                    down = wparam in (WM_KEYDOWN, WM_SYSKEYDOWN)
                    self._pending.append((int(info.vkCode), down, injected, ours))
                    self._post_wake(self._thread_id, WM_DRAIN, 0, 0)
            except Exception:
                pass
        # Always pass the key on: the user's Ctrl, Alt and Space keep working.
        return int(self._next_hook(self._hook, code, wparam, lparam) or 0)

    def drain(self) -> int:
        """Turn everything the hook procedure collected into key events.

        Called on the pump thread, off the input path. The order is the order the keys
        arrived, so a chord is still a chord and a key held down still repeats.
        """
        delivered = 0
        while self._pending:
            vk, down, injected, ours = self._pending.popleft()
            delivered += 1
            self.state.handle(vk, down, injected=injected, ours=ours)
        return delivered

    def uninstall(self) -> None:
        if self._hook:
            try:
                self._dlls("user32").UnhookWindowsHookEx(self._hook)
            finally:
                self._hook = None
                self.calls.append("uninstall")


def _no_wake(*_args: Any) -> int:
    """A backend with no PostThreadMessageW: the events still queue, nothing wakes."""
    return 0


def make_hotkey(
    on_start: Callable[[], None],
    on_end: Callable[[], None],
    *,
    allow_injected: bool = False,
    hotkey: Hotkey | str | None = None,
) -> HotkeyState:
    chosen = PRESETS[DEFAULT_HOTKEY] if hotkey is None else (PRESETS[hotkey] if isinstance(hotkey, str) else hotkey)
    return HotkeyState(on_start=on_start, on_end=on_end, hotkey=chosen, allow_injected=allow_injected)


def hotkey_for(cfg: Any, dlls: DllLoader | None = None) -> tuple[Hotkey, str]:
    """The hotkey to use, and a sentence when the chosen one could not be had.

    A combination something else on this PC already owns is not a hotkey this client can
    use, and using it anyway would leave the person pressing keys that do nothing - or,
    worse, doing something in another program every time they call the agent. So the
    default takes over and the reason is returned to be said out loud. Nothing here is
    silent: a fallback nobody is told about is the same deaf hotkey one step later.
    """

    chosen_name = str(getattr(cfg, "hotkey", "") or DEFAULT_HOTKEY)
    chosen = PRESETS.get(chosen_name, PRESETS[DEFAULT_HOTKEY])
    taken = chord_is_free(chosen, dlls=dlls)
    if not taken:
        return chosen, ""
    fallback = PRESETS[DEFAULT_HOTKEY]
    if chosen.name == fallback.name:
        return chosen, taken
    return fallback, f"{taken}, so {fallback.label} is what calls it"


def chord_is_free(hotkey: Hotkey, dlls: DllLoader | None = None, ident: int = 0xB1) -> str:
    """'' when Windows will let this combination be ours, or the sentence a person reads.

    RegisterHotKey is the only honest test: a combination another program has taken fails
    there. One that succeeds is unregistered again at once, because this client does not
    want the key swallowed - the hook below never swallows anything - it only wants to
    know whether the combination is free before it becomes the way to call the agent.

    A double tap has nothing to register: it is two presses of an ordinary key, and no
    program can own those. It is always free.
    """
    if hotkey.kind != "chord" or len(hotkey.keys) < 2:
        return ""
    loader = dlls or _dll
    if dlls is None and not _on_windows():
        return ""
    mods = 0
    for key in hotkey.keys[:-1]:
        mods |= {VK_CONTROL: 0x0002, VK_MENU: 0x0001, VK_SHIFT: 0x0004}.get(key, 0)
    try:
        user32 = loader("user32")
    except Exception as exc:  # noqa: BLE001 - a machine with no user32 cannot say either
        return f"this machine cannot be asked whether {hotkey.label} is free ({type(exc).__name__})"
    if not user32.RegisterHotKey(None, ident, mods, hotkey.keys[-1]):
        return f"{hotkey.label} is already taken by something else on this PC"
    user32.UnregisterHotKey(None, ident)
    return ""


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
        # Whether a keyboard route exists at all: the hook, or Windows' own hotkey when the
        # hook was refused. `route` says which, because they differ in what they can carry.
        self.installed = False
        self.route = ""
        self.registered = False
        # The preset that actually calls the client. It is the person's choice unless the
        # hook was refused and the choice was the double tap, which needs the hook.
        self.live_hotkey = state.hotkey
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
                code = int(getattr(self._hook, "last_error", 0) or 0)
                self.error = (
                    f"the keyboard hook could not be installed (Windows error {code})"
                    if code
                    else "the keyboard hook could not be installed"
                )
                # A machine that refuses a keyboard hook is a real class of machine -
                # security software, a managed desktop - and on it the hook is the only thing
                # that was broken: Windows' own hotkey needs no hook and is not refused by
                # the same policy. So the chord is registered there rather than leaving the
                # pill as the only way in. A double tap cannot be expressed this way, so a
                # person who chose the tap gets the shipped chord, and the card says which
                # keys those are.
                if not self._register_chord(user32):
                    return
                self.route = "registerhotkey"
                self.installed = True
                self._ready.set()
                self._pump_registered(user32, msg)
                return
            self.route = "hook"
            self._ready.set()
            while True:
                got = int(user32.GetMessageW(ctypes.byref(msg), None, 0, 0))
                # Everything the hook collected since the last turn, including what came
                # with the quit: the chord that closed the panel was still a chord.
                self._hook.drain()
                if got in (0, -1):  # WM_QUIT, or the queue failed
                    return
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:  # a DLL that is not there, or a thread that was torn down
            self.error = f"the hotkey hook failed ({type(exc).__name__}: {exc})"
        finally:
            # The hook goes with the pump, whatever ended it, and so does a registered
            # combination: a hotkey that outlives its pump is a key the person presses with
            # nothing on the other end.
            self.installed = False
            self._ready.set()
            try:
                self._hook.uninstall()
            except Exception:
                pass
            if self.registered:
                try:
                    user32.UnregisterHotKey(None, HOTKEY_ID)
                except Exception:
                    pass
                self.registered = False
            self.calls.append("unhook")

    def _register_chord(self, user32: Any) -> bool:
        """Ask Windows for the chord itself: the way in that installs nothing.

        `RegisterHotKey` is the simpler mechanism, it does not sit in the input path, and the
        software that refuses a keyboard hook does not refuse this. The costs are real and
        are why this is the fallback rather than the first choice: Windows takes the
        combination, so it no longer reaches the app in front, and there is no release
        message, so the pump polls for the key coming up.
        """
        hotkey = self.state.hotkey
        if hotkey.kind != "chord":
            hotkey = PRESETS[DEFAULT_HOTKEY]
            # The state has to be switched with it: a press of the chord driven through a
            # state that is still watching for a double tap is a press nothing answers, which
            # is the deaf hotkey this whole path exists to avoid.
            self.state.hotkey = hotkey
        self.live_hotkey = hotkey
        mods = 0
        for key in hotkey.keys[:-1]:
            mods |= _MODIFIERS.get(key, 0)
        try:
            ok = bool(user32.RegisterHotKey(None, HOTKEY_ID, mods, hotkey.keys[-1]))
        except Exception as exc:  # noqa: BLE001 - a DLL that is not there is an answer
            self.calls.append("register_hotkey_failed")
            self.error = f"{self.error}; Windows' own hotkey could not be registered either ({type(exc).__name__})"
            return False
        self.calls.append("register_hotkey" if ok else "register_hotkey_failed")
        if not ok:
            # The combination is someone else's. Nothing else to try, and the sentence the
            # card reads already carries the hook's own reason.
            self.error = f"{self.error}; Windows' own hotkey could not be registered either"
        self.registered = ok
        return ok

    def _pump_registered(self, user32: Any, msg: Any) -> None:
        """The message loop for a chord Windows holds for us.

        The same pump shape as the hook's, for the same reason: the thread has to be
        pumping for Windows to deliver anything to it, and it is ended through WM_QUIT.
        """
        while True:
            got = int(user32.GetMessageW(ctypes.byref(msg), None, 0, 0))
            if got in (0, -1):  # WM_QUIT, or the queue failed
                return
            if int(getattr(msg, "message", 0)) == WM_HOTKEY:
                self._held(user32, msg)
                continue
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _held(self, user32: Any, msg: Any) -> None:
        """One press of a registered chord: start, then wait for the keys to come up.

        Windows says nothing when the combination is released, so the release is read from
        the key's own state. The chord is driven through the same `HotkeyState` the hook
        drives, so a registered press opens and closes the microphone exactly as a hooked
        one does - which is the whole point of keeping it as the fallback.
        """
        keys = self.live_hotkey.keys
        for vk in keys:
            self.state.key_down(vk)
        try:
            deadline = time.monotonic() + MAX_HOLD_S
            while time.monotonic() < deadline:
                if not int(user32.GetAsyncKeyState(keys[-1])) & 0x8000:
                    break
                # A quit that arrives mid-hold is left in the queue for the pump to take,
                # so the thread still ends the way `stop` ends every other.
                if user32.PeekMessageW(ctypes.byref(msg), None, WM_QUIT, WM_QUIT, 0):
                    break
                time.sleep(HOLD_POLL_S)
        finally:
            for vk in reversed(keys):
                self.state.key_up(vk)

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
