"""The talk chord where every key arrives injected: Remote Desktop, remapping tools.

The chord opens the microphone, so an injected chord is ignored by default - otherwise
any program on the machine could open it. Remote Desktop and remapping tools mark every
key they deliver as injected, so those setups had no chord at all, and the only sign was
a counter nobody reads. Two things are tested here: the opt-in accepts injected chords
while still refusing the agent's own, and the person is told when the chord has not been
able to fire, with the way back that does work.
"""

from __future__ import annotations

from drishti.client.hotkey import VK_CONTROL, VK_MENU, VK_SPACE, chord_unreachable, make_hotkey


def _state(**kwargs: bool) -> tuple[object, list[str]]:
    events: list[str] = []
    state = make_hotkey(lambda: events.append("start"), lambda: events.append("end"), **kwargs)
    return state, events


def _chord(state: object, *, injected: bool, ours: bool = False) -> None:
    for vk in (VK_CONTROL, VK_MENU, VK_SPACE):
        state.handle(vk, True, injected=injected, ours=ours)  # type: ignore[attr-defined]


def test_an_injected_chord_is_ignored_by_default_and_counted() -> None:
    state, events = _state()
    _chord(state, injected=True)
    assert events == []
    assert state.foreign == 3  # type: ignore[attr-defined]
    assert state.started == 0  # type: ignore[attr-defined]


def test_the_opt_in_accepts_an_injected_chord_and_says_it_did() -> None:
    state, events = _state(allow_injected=True)
    _chord(state, injected=True)
    assert events == ["start"]
    assert state.started == 1  # type: ignore[attr-defined]
    assert state.accepted_injected == 3  # type: ignore[attr-defined]
    assert state.foreign == 0  # type: ignore[attr-defined]
    for vk in (VK_CONTROL, VK_MENU, VK_SPACE):
        state.handle(vk, False, injected=True, ours=False)  # type: ignore[attr-defined]
    assert events == ["start", "end"]


def test_the_agents_own_injections_are_refused_even_with_the_opt_in() -> None:
    state, events = _state(allow_injected=True)
    _chord(state, injected=True, ours=True)
    assert events == []
    assert state.started == 0  # type: ignore[attr-defined]
    assert state.accepted_injected == 0  # type: ignore[attr-defined]


def test_a_real_keyboard_chord_still_works() -> None:
    state, events = _state()
    _chord(state, injected=False)
    assert events == ["start"]
    assert state.foreign == 0  # type: ignore[attr-defined]


def test_the_person_is_told_when_the_chord_could_not_fire() -> None:
    state, _ = _state()
    assert chord_unreachable(state) is None  # type: ignore[arg-type]
    _chord(state, injected=True)
    note = chord_unreachable(state)  # type: ignore[arg-type]
    assert note is not None
    assert "Remote Desktop" in note
    assert "--allow-injected-chord" in note
    assert "icon" in note


def test_nothing_is_said_once_a_chord_has_fired() -> None:
    state, _ = _state()
    _chord(state, injected=True)
    _chord(state, injected=False)
    assert chord_unreachable(state) is None  # type: ignore[arg-type]
