"""The hotkey can be chosen, and the double tap does not fire while you are typing.

Windows will not give a global hotkey a single key, and every two-key combination worth
having is already someone's, so the one that feels like a single button is a double tap of
Ctrl - detected by the hook that already sees every key, not registered with Windows.

The three things that decide whether that is good or annoying are asserted here, because
each of them is a way to get it wrong:

* it does not fire while the person is typing normally: a Ctrl press with another key in
  it is a shortcut, and two separate taps in ordinary work are too far apart;
* it does not swallow the key: the hook passes every event on, and the state only reads;
* a chord that something else already owns says so instead of going deaf.
"""

from __future__ import annotations

from typing import Any

import pytest

from drishti.client.hotkey import (
    DEFAULT_HOTKEY,
    PRESETS,
    VK_CONTROL,
    VK_MENU,
    VK_SPACE,
    VK_SHIFT,
    Hotkey,
    HotkeyState,
    chord_is_free,
    make_hotkey,
)


def a_state(kind: str = "double-ctrl") -> tuple[HotkeyState, list[str], dict[str, float]]:
    said: list[str] = []
    now = {"t": 100.0}

    state = HotkeyState(
        on_start=lambda: said.append("start"),
        on_end=lambda: said.append("end"),
        hotkey=PRESETS[kind],
        clock=lambda: now["t"],
    )
    return state, said, now


def a_tap(state: HotkeyState, now: dict[str, float], *, at: float, last: float = 0.03) -> None:
    now["t"] = at
    state.handle(VK_CONTROL, True)
    now["t"] = at + last
    state.handle(VK_CONTROL, False)


def test_the_default_is_the_chord_that_has_always_shipped() -> None:
    """Ctrl+Alt+Space is the one combination this build knows is free on Windows."""
    assert DEFAULT_HOTKEY == "ctrl+alt+space"
    state = make_hotkey(lambda: None, lambda: None)
    assert state.hotkey.keys == (VK_CONTROL, VK_MENU, VK_SPACE)
    assert state.hotkey.kind == "chord"


def test_the_chord_still_holds_to_talk() -> None:
    state, said, now = a_state("ctrl+alt+space")
    for key in (VK_CONTROL, VK_MENU, VK_SPACE):
        state.handle(key, True)
    assert said == ["start"], said
    state.handle(VK_SPACE, False)
    assert said == ["start", "end"], said


def test_two_clean_taps_start_and_again_sends() -> None:
    state, said, now = a_state()
    a_tap(state, now, at=100.0)
    a_tap(state, now, at=100.1)
    assert said == ["start"], f"a double tap did not open the microphone: {said}"
    assert state.taps == 1
    a_tap(state, now, at=110.0)
    a_tap(state, now, at=110.1)
    assert said == ["start", "end"], f"a second double tap did not send: {said}"


def test_a_ctrl_press_with_another_key_in_it_is_a_shortcut_not_a_tap() -> None:
    """Ctrl+C twice in a row is not the microphone, however fast it is."""
    state, said, now = a_state()
    for at in (100.0, 100.1):
        now["t"] = at
        state.handle(VK_CONTROL, True)
        state.handle(ord("C"), True)
        state.handle(ord("C"), False)
        state.handle(VK_CONTROL, False)
    assert said == [], f"a shortcut fired the hotkey: {said}"


def test_two_taps_too_far_apart_are_two_taps() -> None:
    """A third of a second apart is two taps, not one.

    The gap is written as seconds, not as `DOUBLE_TAP_S + something`: a test that steps
    back from the constant it is testing moves with it, so widening the window to thirty
    seconds leaves the test passing. That shape was here, and this is the fix.
    """
    state, said, now = a_state()
    a_tap(state, now, at=100.0)
    a_tap(state, now, at=100.35)
    assert said == [], f"two separate taps fired the hotkey: {said}"


def test_a_long_ctrl_press_is_a_hold_not_a_tap() -> None:
    """Somebody leaning on Ctrl is not tapping it.

    The second press is inside the double-tap window of the first press's *end*, so only
    the length of the first press can keep this from firing - which is the rule under
    test. Put the second press before the first one ended and the clock alone would pass
    the test, mutation or not.

    The half second is written as half a second, not as `TAP_MAX_S + 0.1`, for the same
    reason as the test above: a press that grows with the bound never tests the bound.
    """
    state, said, now = a_state()
    a_tap(state, now, at=100.0, last=0.5)  # a press from 100.0 to 100.5, well past a tap
    a_tap(state, now, at=100.6)
    assert said == [], f"a held Ctrl counted as a tap: {said}"


def test_auto_repeat_is_not_a_second_press() -> None:
    """A held key repeats down events; the second one must not count as a tap."""
    state, said, now = a_state()
    now["t"] = 100.0
    state.handle(VK_CONTROL, True)
    now["t"] = 100.1
    state.handle(VK_CONTROL, True)  # auto-repeat, not a new press
    assert state.tap_started == 100.0, state.tap_started
    assert said == [], said


def test_the_chord_answers_whether_windows_will_give_it_to_us() -> None:
    """RegisterHotKey is the only honest test, and it is unregistered again at once."""

    class User32:
        def __init__(self, free: bool) -> None:
            self.free = free
            self.registered: list[tuple[Any, ...]] = []
            self.unregistered: list[int] = []

        def RegisterHotKey(self, window: Any, ident: int, mods: int, key: int) -> int:  # noqa: N802
            self.registered.append((window, ident, mods, key))
            return 1 if self.free else 0

        def UnregisterHotKey(self, window: Any, ident: int) -> int:  # noqa: N802
            self.unregistered.append(ident)
            return 1

    def loader(user32: User32) -> Any:
        return lambda name: user32

    free = User32(True)
    assert chord_is_free(PRESETS["ctrl+alt+space"], dlls=loader(free)) == ""
    assert free.registered == [(None, 0xB1, 0x0002 | 0x0001, VK_SPACE)], free.registered
    assert free.unregistered == [0xB1], "the probe left the combination registered"

    taken = User32(False)
    said = chord_is_free(PRESETS["ctrl+alt+space"], dlls=loader(taken))
    assert "already taken" in said, said
    assert taken.unregistered == [], "an unregistered key was unregistered anyway"


def test_a_double_tap_has_nothing_to_register() -> None:
    """Two presses of an ordinary key cannot be owned by anyone, so it is always free."""

    def no_dlls(name: str) -> Any:
        raise AssertionError("a double tap asked Windows for a hotkey it cannot register")

    assert chord_is_free(PRESETS["double-ctrl"], dlls=no_dlls) == ""


def test_a_chosen_hotkey_can_be_a_name_or_a_preset() -> None:
    state = make_hotkey(lambda: None, lambda: None, hotkey="double-ctrl")
    assert state.hotkey.kind == "double-tap"
    mine = Hotkey(name="mine", label="mine", kind="chord", keys=(VK_CONTROL, VK_SHIFT, ord("J")))
    assert make_hotkey(lambda: None, lambda: None, hotkey=mine).hotkey is mine


def test_a_chosen_hotkey_is_written_to_the_config_and_read_back(tmp_path: Any) -> None:
    """The settings screen writes the same line a person would, and checks it landed."""
    import tomllib

    from drishti.client.setup import save_hotkey

    target = tmp_path / "config.toml"
    target.write_text('provider = "fake:"\n', encoding="utf-8")
    saved = save_hotkey("double-ctrl", target)
    body = tomllib.loads(saved.read_text(encoding="utf-8"))
    assert body["hotkey"] == "double-ctrl", body
    assert body["provider"] == "fake:", "saving the hotkey dropped another setting"

    from drishti.config import load_config

    assert load_config(saved).hotkey == "double-ctrl"


def test_a_hotkey_this_build_does_not_have_is_refused(tmp_path: Any) -> None:
    """Saved cleanly and then doing nothing is the failure a settings screen must not have."""
    from drishti.client.setup import save_hotkey

    target = tmp_path / "config.toml"
    target.write_text("", encoding="utf-8")
    with pytest.raises(ValueError) as refused:
        save_hotkey("double-tap-alt", target)
    assert "double-tap-alt" in str(refused.value), str(refused.value)
    assert target.read_text(encoding="utf-8") == "", "a refused hotkey was written anyway"


def test_a_taken_chord_falls_back_to_the_default_and_says_so() -> None:
    """Never silently deaf: the person is told which one is being used instead."""
    from drishti.client.hotkey import hotkey_for

    class User32:
        def __init__(self, free: bool) -> None:
            self.free = free

        def RegisterHotKey(self, *args: Any) -> int:  # noqa: N802
            return 1 if self.free else 0

        def UnregisterHotKey(self, *args: Any) -> int:  # noqa: N802
            return 1

    taken = type("Dlls", (), {"__call__": lambda self, name: User32(False)})()
    chosen, said = hotkey_for(type("Cfg", (), {"hotkey": "ctrl+alt+space"})(), dlls=taken)
    assert chosen.name == "ctrl+alt+space"
    assert "already taken" in said, said

    free = type("Dlls", (), {"__call__": lambda self, name: User32(True)})()
    chosen, said = hotkey_for(type("Cfg", (), {"hotkey": "ctrl+alt+space"})(), dlls=free)
    assert chosen.name == "ctrl+alt+space"
    assert said == "", said


def test_a_double_tap_is_never_refused_for_being_taken() -> None:
    """Two presses of an ordinary key cannot be owned, so there is nothing to fall back from."""
    from drishti.client.hotkey import hotkey_for

    def no_dlls(name: str) -> Any:
        raise AssertionError("a double tap asked Windows for a hotkey it cannot register")

    chosen, said = hotkey_for(type("Cfg", (), {"hotkey": "double-ctrl"})(), dlls=no_dlls)
    assert chosen.name == "double-ctrl"
    assert said == "", said
