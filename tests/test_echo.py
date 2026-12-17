"""Our own voice through the microphone: echo, a person over it, and silence.

The signals are built here rather than recorded, because the point is the
decision, and a decision can be tested exactly: a delayed quiet copy of what we
played is our echo; the same echo with an unrelated voice added is a person.

The shape of the two arrays is the shape the gate asks for in real life. "Now" is
the end of both: the played history runs a little past the microphone block,
because the echo of the newest samples has not come back yet, and the microphone
block is the last half second of what was heard.
"""

from __future__ import annotations

import numpy as np

from drishti.voice.echo import Reference, SelfVoiceGate, estimate_delay

SR = 16000
MAX_DELAY_S = 0.4
BLOCK_S = 0.5


def speech_like(seconds: float = 1.6, seed: int = 3) -> np.ndarray:
    """Syllables over band-limited noise: structure to align on, like a voice."""
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    x = rng.normal(0, 1, n).astype(np.float32)
    syllables = 6
    env = np.zeros(n, dtype=np.float32)
    width = max(1, n // (syllables * 2))
    for k in range(syllables):
        start = k * 2 * width + width // 3
        env[start:start + width] = np.hanning(width)
    kernel = np.hanning(64)
    x = np.convolve(x, kernel / kernel.sum(), mode="same") * env
    x *= 0.6 / (np.abs(x).max() + 1e-9)
    return (x * 32767 * 0.5).astype(np.int16)


def build(ms: int = 120, gain: float = 0.35, extra: np.ndarray | None = None,
          seconds: float = 1.6, block_s: float = BLOCK_S):
    """A played history and the microphone block, both ending at the same instant."""
    ours = speech_like(seconds)
    n = ours.size
    total = n + int(MAX_DELAY_S * SR)          # "now"
    full = np.zeros(total, dtype=np.float32)    # the microphone's whole hearing
    delay = int(ms * SR / 1000)
    full[delay:delay + n] = ours.astype(np.float32) * gain
    block = int(block_s * SR)
    if extra is not None:
        # The person talks over the part of the utterance the block covers.
        start = max(0, total - block)
        m = min(extra.size, total - start)
        full[start:start + m] += extra[:m].astype(np.float32)
    mic = np.clip(full[-block:], -32768, 32767).astype(np.int16)

    ref = Reference()
    played = np.zeros(total, dtype=np.int16)
    played[:n] = ours
    ref.play(played.tobytes(), now=0.0, duration_s=total / SR)
    return ref, mic


def verdicts_of(gate: SelfVoiceGate, mic: np.ndarray, block: int = 2560) -> list[str]:
    return [gate.classify(mic[i:i + block].tobytes(), now=0.0)
            for i in range(0, mic.size - block, block)]


def test_our_own_echo_is_not_a_person():
    ref, mic = build(ms=120, gain=0.35)
    seen = verdicts_of(SelfVoiceGate(ref), mic)
    assert seen, "no blocks were classified"
    assert "other" not in seen, seen
    assert seen.count("self") >= len(seen) // 2, seen


def test_a_person_speaking_over_us_still_gets_through():
    """A person over our own voice reaches the caller.

    This used to assert that half the blocks were called a person. The run rule
    now holds a verdict back until 480 ms of consecutive speech looks like
    somebody else, so on this synthetic stream - where the verdicts alternate -
    it asserts that a person is detected at all. Sustained detection, and the
    delay the rule adds, are measured on real audio in docs/ECHO.md.
    """
    ref, mic = build(ms=120, gain=0.35, extra=speech_like(1.0, seed=99), block_s=1.0)
    seen = verdicts_of(SelfVoiceGate(ref), mic)
    assert "other" in seen, seen


def test_a_room_that_echoes_late_is_still_our_own_voice():
    ref, mic = build(ms=300, gain=0.25)
    seen = verdicts_of(SelfVoiceGate(ref), mic)
    assert "other" not in seen, seen


def test_when_we_are_not_playing_every_voice_is_somebody_else():
    gate = SelfVoiceGate(Reference())
    assert gate.classify(speech_like(0.5).tobytes(), now=0.0) == "other"


def test_a_quiet_room_is_silence_not_a_person():
    gate = SelfVoiceGate(Reference())
    assert gate.classify(np.zeros(2560, dtype=np.int16).tobytes(), now=0.0) == "silence"


def test_the_delay_search_finds_a_lag_it_was_never_told():
    ours = speech_like(1.6)
    n = ours.size
    total = n + int(MAX_DELAY_S * SR)
    ref = np.zeros(total, dtype=np.float32)
    ref[:n] = ours.astype(np.float32)
    delay = int(0.18 * SR)
    mic = np.zeros(total, dtype=np.float32)
    mic[delay:delay + n] = ours.astype(np.float32) * 0.3
    block = int(BLOCK_S * SR)
    lag, score = estimate_delay(mic[-block:], ref, max_delay=int(MAX_DELAY_S * SR))
    assert abs(lag - delay) <= 16, (lag, score)
    assert score > 0.8, score


def test_the_single_place_that_answers_is_a_person():
    from drishti.voice.echo import PersonVoice
    ref, mic = build(ms=120, gain=0.35)
    people: list[str] = []
    voice = PersonVoice(SelfVoiceGate(ref), on_person=lambda: people.append("person"))
    for i in range(0, mic.size - 2560, 2560):
        voice.heard(mic[i:i + 2560].tobytes(), now=0.0)
    assert people == [], "our own echo must never start a turn"
    assert voice.heard_self > 0

    ref2, mic2 = build(ms=120, gain=0.35, extra=speech_like(1.0, seed=99), block_s=1.0)
    voice2 = PersonVoice(SelfVoiceGate(ref2), on_person=lambda: people.append("person"))
    for i in range(0, mic2.size - 2560, 2560):
        voice2.heard(mic2[i:i + 2560].tobytes(), now=0.0)
    assert people, "a person talking over us must still start a turn"


def test_the_barge_in_machine_is_not_told_about_our_own_voice():
    from drishti.voice.echo import BargeInGate, PersonVoice
    from drishti.voice.turns import BargeIn

    ref, mic = build(ms=120, gain=0.35)
    machine = BargeIn()
    machine.assistant_starts_speaking(at_ms=0, text="The file is in the")
    wire = BargeInGate(PersonVoice(SelfVoiceGate(ref)), machine)
    for i in range(0, mic.size - 2560, 2560):
        wire.block(mic[i:i + 2560].tobytes(), now=0.0, at_ms=i // 16)
    assert machine.turn.interrupted is False, "our own echo must not interrupt us"
    assert wire.started == 0
    assert wire.ignored_self > 0

    ref2, mic2 = build(ms=120, gain=0.35, extra=speech_like(1.0, seed=99), block_s=1.0)
    machine2 = BargeIn()
    machine2.assistant_starts_speaking(at_ms=0, text="The file is in the")
    wire2 = BargeInGate(PersonVoice(SelfVoiceGate(ref2)), machine2)
    for i in range(0, mic2.size - 2560, 2560):
        wire2.block(mic2[i:i + 2560].tobytes(), now=0.0, at_ms=i // 16)
    assert wire2.started > 0, "a person over us must interrupt us"
    assert machine2.turn.interrupted is True


def _tone(seed: int, seconds: float = 1.0) -> np.ndarray:
    """Noise under a slow envelope: band energy that moves, like speech does.

    A steady tone is useless here - its band pattern is a flat line, so a
    comparison that only looks at how bands change over time has nothing to
    correlate and scores zero. That is a property of the test signal, not a
    failure of the comparison, and it is why the first version of this test
    proved nothing.
    """
    rng = np.random.default_rng(seed)
    n = int(seconds * 16000)
    noise = rng.normal(0, 1, n)
    env = np.abs(np.sin(2 * np.pi * (1.5 + seed) * np.arange(n) / 16000.0)) + 0.2
    return (noise * env * 3000).astype(np.float32)


def _window(source: np.ndarray, delay: int, gain: float, window: int = 8000) -> np.ndarray:
    """The last half second of what the microphone would hear: a delayed, quieter copy."""
    echo = np.concatenate([np.zeros(delay, dtype=np.float32), source * gain])
    return echo[-window:]


def test_band_comparison_matches_a_delayed_quieter_copy():
    """The same sound, late and quieter, leaves almost nothing unexplained."""
    from drishti.voice.echo import estimate_delay_mel, unexplained_mel

    played = _tone(1, seconds=2.0)
    mic = _window(played, delay=2880, gain=0.4)
    lag, score = estimate_delay_mel(mic, played, max_delay=6400)
    assert score > 0.8, score
    assert unexplained_mel(mic, played, lag) < 0.25


def test_band_comparison_rejects_a_different_voice():
    """A different sound is not explained by the reference, whatever the gain."""
    from drishti.voice.echo import estimate_delay_mel, unexplained_mel

    played = _tone(1, seconds=2.0)
    mic = _window(_tone(7, seconds=2.0), delay=2880, gain=0.4)
    lag, _ = estimate_delay_mel(mic, played, max_delay=6400)
    assert unexplained_mel(mic, played, lag) > 0.5


def test_a_short_run_of_other_blocks_does_not_reach_the_caller():
    """Our echo comes in pairs; a person does not. Two blocks are held back."""
    from drishti.voice.echo import Reference, SelfVoiceGate

    ref = Reference()
    ref.play(speech_like(1.5).tobytes(), now=0.0, duration_s=1.5)
    # residual 0 means nothing is ever explained, so every block is raw "other" and
    # the only thing under test is the run rule.
    gate = SelfVoiceGate(ref, comparison="mel", residual=-1.0, consecutive_other_ms=480)
    block = speech_like(0.16, seed=7).astype(np.int16).tobytes()
    # 160 ms blocks: the first three are too short to line anything up against,
    # so the run starts at the fourth, and 480 ms of it is reached at the sixth.
    seen = [gate.classify(block, now=0.16 * i) for i in range(1, 7)]
    assert seen[:5] == ["self"] * 5, seen
    assert seen[5] == "other", seen
