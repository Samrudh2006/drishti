"""Whose voice is that: ours coming back, or a person talking over us.

The problem this solves is a correctness bug, not a polish item. Barge-in stops an
action the moment speech starts. Drishti speaks through the same room its
microphone is in, so its own voice arrives back a few hundred milliseconds later
and quieter, and an energy detector cannot tell the difference. Without this, the
first thing a talking assistant does is interrupt itself.

How it decides, and why this way:

* It keeps the audio we actually played. A gate that guesses what we said is a
  gate that will one day guess wrong; the reference is the bytes handed to the
  speaker, so there is nothing to guess.
* It searches the delay instead of assuming one. The loopback delay depends on the
  audio stack and the room, and it moves; a fixed delay is right for one laptop
  and wrong for the next.
* It measures what is left over. If our own output, delayed and scaled, explains
  the microphone, there is nobody else in the room. If there is a residual, a
  person is talking over us, and that residual is the thing that must still be
  able to interrupt.

Nothing here needs a sound card: the reference and the microphone are arrays, and
the tests build both.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from typing import Any

import numpy as np

SAMPLE_RATE = 16000
# A loopback delay longer than this is not a speaker and a microphone in the same
# room, it is something else, and searching beyond it costs accuracy everywhere.
MAX_DELAY_MS = 400
# Below this the microphone is hearing nothing worth classifying.
FLOOR_RMS = 0.004
# The share of the microphone signal our own output may leave unexplained before
# it counts as somebody else.
RESIDUAL = 0.45
# How much microphone is classified at once. A single 80 ms block is too short to
# line two signals up; half a second is long enough to find a lag in.
WINDOW_S = 0.5
# How well our own band pattern has to line up with what the microphone heard
# before the block counts as ours. Set from the measured separation, not chosen.
MEL_MATCH = 0.5
# Below this much audio there is not enough to line anything up against, and a
# decision this early cannot barge in anyway: the barge-in machine's own minimum
# is 250 ms of speech. While we are playing, an early block is our echo until
# something says otherwise.
MIN_EVIDENCE_S = 0.5


class Reference:
    """The audio we have played, kept for a few seconds so it can be compared."""

    def __init__(self, history_s: float = 4.0, sample_rate: int = SAMPLE_RATE) -> None:
        self.sample_rate = sample_rate
        self._history: deque[int] = deque(maxlen=int(history_s * sample_rate))
        self._playing_until = 0.0
        self.played_samples = 0

    def play(self, pcm: bytes, *, now: float = 0.0, duration_s: float | None = None) -> None:
        """Our own output, as handed to the speaker."""
        x = np.frombuffer(pcm, dtype=np.int16)
        self._history.extend(int(v) for v in x)
        self.played_samples += int(x.size)
        if duration_s is not None:
            self._playing_until = now + duration_s

    def playing(self, now: float = 0.0) -> bool:
        return now < self._playing_until or len(self._history) > 0

    def tail(self, samples: int) -> np.ndarray | None:
        if samples <= 0 or not self._history:
            return None
        n = min(samples, len(self._history))
        return np.array(list(self._history)[-n:], dtype=np.float32)

    def clear(self) -> None:
        self._history.clear()
        self._playing_until = 0.0


def estimate_delay(mic: np.ndarray, ref: np.ndarray, *, max_delay: int) -> tuple[int, float]:
    """The delay, and how well our output explains the microphone at that delay.

    Both arrays end at "now": the reference is longer by `max_delay`, because the
    echo of our newest samples has not come back yet. So the reference segment
    that matches the microphone sits at `max_delay - lag` past the start.

    The search runs on the signal decimated by 8, not on its envelope: a speaker
    and a microphone in the same room keep the waveform, and a waveform is a far
    sharper thing to correlate than loudness, which barely moves inside a word.
    """
    step = 8
    m = mic[::step].astype(np.float64)
    r = ref[::step].astype(np.float64)
    if m.size < 8 or r.size <= m.size:
        return 0, 0.0
    max_lag = min(r.size - m.size, max_delay // step)
    m = m - m.mean()
    m_norm = float(np.linalg.norm(m)) + 1e-12
    best_lag, best_score = 0, -1.0
    for lag in range(0, max_lag + 1):
        seg = r[r.size - m.size - lag: r.size - lag]
        if seg.size != m.size:
            continue
        seg = seg - seg.mean()
        denom = m_norm * (float(np.linalg.norm(seg)) + 1e-12)
        if denom <= 1e-12:
            continue
        score = float(np.dot(m, seg) / denom)
        if score > best_score:
            best_lag, best_score = lag * step, score
    return best_lag, best_score


def unexplained(mic: np.ndarray, ref: np.ndarray, lag: int) -> float:
    """What share of the microphone our own output, at that lag, cannot explain."""
    offset = max(0, ref.size - mic.size - lag)
    seg = ref[offset:offset + mic.size]
    if seg.size != mic.size:
        return 1.0
    denom = float(np.dot(seg, seg))
    if denom <= 1e-9:
        return 1.0
    gain = float(np.dot(mic, seg) / denom)
    residual = mic - gain * seg
    mic_rms = float(np.sqrt(np.mean(mic ** 2))) + 1e-9
    return float(np.sqrt(np.mean(residual ** 2))) / mic_rms


def _envelope(x: np.ndarray, frame: int = 160) -> np.ndarray:
    """Loudness per 10 ms: the shape a filter leaves alone."""
    if x.size < frame:
        return np.asarray(np.abs(x))
    trimmed = x[: x.size // frame * frame].reshape(-1, frame)
    return np.asarray(np.abs(trimmed).mean(axis=1))


def estimate_delay_env(mic: np.ndarray, ref: np.ndarray, *, max_delay: int) -> tuple[int, float]:
    """The delay that best lines the loudness up, and how well it lines up.

    Why this exists next to the waveform search: measured on 17 Dec, playing our
    own voice through a 44.1 kHz sink and capturing it at 16 kHz - two resamples,
    which is what a sound card does - took the waveform match from 1.00 to below
    the threshold, and the gate then read our own echo as a person 5 times out of
    5. A filter changes phase and fine structure; it barely touches how loud the
    signal is from one 10 ms to the next. So the envelope is the comparison that
    survives the path a laptop actually has.
    """
    em, er = _envelope(mic), _envelope(ref)
    if em.size < 4 or er.size <= em.size:
        return 0, 0.0
    d_frames = er.size - em.size
    best_lag, best_score = 0, -1.0
    for lag_frames in range(0, d_frames + 1):
        window = er[d_frames - lag_frames: d_frames - lag_frames + em.size]
        if window.size != em.size:
            continue
        a = em - em.mean()
        b = window - window.mean()
        denom = float(np.linalg.norm(a) * np.linalg.norm(b))
        if denom <= 1e-12:
            continue
        score = float(np.dot(a, b) / denom)
        if score > best_score:
            best_lag, best_score = lag_frames * 160, score
    return best_lag, best_score


def unexplained_env(mic: np.ndarray, ref: np.ndarray, lag: int) -> float:
    """What share of the loudness our own output cannot explain, 0..1."""
    em = _envelope(mic)
    er = _envelope(ref)
    d_frames = er.size - em.size
    if d_frames < 0:
        return 1.0
    frames = max(0, lag // 160)
    seg = er[d_frames - frames: d_frames - frames + em.size]
    if seg.size != em.size:
        return 1.0
    denom = float(np.dot(seg, seg))
    if denom <= 1e-9:
        return 1.0
    gain = float(np.dot(em, seg) / denom)
    residual = em - gain * seg
    base = float(np.sqrt(np.mean(em ** 2))) + 1e-9
    return float(np.sqrt(np.mean(residual ** 2))) / base


# --- band comparison: the one that can survive a real sound card ---------------
#
# The waveform comparison above is exact and dies on a real loopback: the sound
# card resamples twice and filters, so two signals that are the same sound no
# longer line up sample for sample. The envelope survives the filter but throws
# away everything but loudness, which is why our own echo came back as a person.
# What survives both is the spectrum: which frequencies are loud, and when. It is
# the same front end the wake word uses, for the same reason.

MEL_BANDS = 16
MEL_FRAME = 320          # 20 ms
MEL_HOP = 160            # 10 ms
MEL_LOW_HZ = 200.0
MEL_HIGH_HZ = 3400.0


def mel_bands(x: np.ndarray) -> np.ndarray:
    """Log band energies, one row per 20 ms frame, bands spaced by ear not by Hz."""
    x = np.asarray(x, dtype=np.float32)
    if x.size < MEL_FRAME:
        return np.zeros((0, MEL_BANDS), dtype=np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(x, MEL_FRAME)[::MEL_HOP]
    spec = np.abs(np.fft.rfft(frames * np.hanning(MEL_FRAME), axis=1))
    freqs = np.fft.rfftfreq(MEL_FRAME, 1.0 / SAMPLE_RATE)
    edges = np.geomspace(MEL_LOW_HZ, MEL_HIGH_HZ, MEL_BANDS + 1)
    out = np.zeros((spec.shape[0], MEL_BANDS), dtype=np.float32)
    for b in range(MEL_BANDS):
        mask = (freqs >= edges[b]) & (freqs < edges[b + 1])
        if mask.any():
            out[:, b] = spec[:, mask].mean(axis=1)
    return np.log1p(out)


def _band_track(x: np.ndarray) -> np.ndarray:
    """Total log band energy per frame: the 1-D signal a delay can be found in."""
    bands = mel_bands(x)
    return bands.sum(axis=1) if bands.size else np.zeros(0, dtype=np.float32)


def estimate_delay_mel(mic: np.ndarray, ref: np.ndarray, *, max_delay: int) -> tuple[int, float]:
    """Delay in samples, found on band energy over time so a resample cannot hide it."""
    m = _band_track(mic)
    r = _band_track(ref)
    if m.size < 3 or r.size < m.size:
        return 0, 0.0
    m = m - m.mean()
    r = r - r.mean()
    max_frames = min(r.size - m.size, max(1, max_delay // MEL_HOP))
    best_lag, best = 0, -1.0
    for shift in range(0, max_frames + 1):
        seg = r[r.size - m.size - shift: r.size - shift] if shift else r[r.size - m.size:]
        den = float(np.linalg.norm(m) * np.linalg.norm(seg)) + 1e-9
        score = float(np.dot(m, seg) / den)
        if score > best:
            best, best_lag = score, shift
    return best_lag * MEL_HOP, max(best, 0.0)


def unexplained_mel(mic: np.ndarray, ref: np.ndarray, lag: int) -> float:
    """Share of the microphone's band pattern our own output cannot account for.

    Per band the two are compared after removing their own average level, so a
    quiet echo and a loud one both count as ours, and a gain fit absorbs how much
    the room and the microphone changed the level.
    """
    bm = mel_bands(np.asarray(mic, dtype=np.float32))
    br = mel_bands(np.asarray(ref, dtype=np.float32))
    if bm.shape[0] < 4 or br.shape[0] < bm.shape[0]:
        return 1.0
    offset = min(max(0, lag // MEL_HOP), br.shape[0] - bm.shape[0])
    seg = br[br.shape[0] - bm.shape[0] - offset: br.shape[0] - offset]
    a = bm - bm.mean(axis=0, keepdims=True)
    b = seg - seg.mean(axis=0, keepdims=True)
    gain = float(np.sum(a * b) / (np.sum(b * b) + 1e-9))
    residual = a - gain * b
    return float(np.linalg.norm(residual) / (np.linalg.norm(a) + 1e-9))


class SelfVoiceGate:
    """Classify microphone audio: silence, our own voice, or somebody else."""

    def __init__(self, reference: Reference, *, floor_rms: float = FLOOR_RMS,
                 residual: float = RESIDUAL, max_delay_ms: int = MAX_DELAY_MS,
                 comparison: str = "mel", consecutive_other_ms: int = 480) -> None:
        if comparison not in ("mel", "waveform"):
            raise ValueError("comparison is 'mel' or 'waveform'")
        # A caller should use "mel". "waveform" is kept because it is the exact
        # comparison and it is the one that passes a simulated path; it is not
        # the one that passes a real sound card, and it must not be turned on.
        self.comparison = comparison
        # How much speech in a row has to look like somebody else before we say so.
        # Our own echo produces pairs, 320 ms of it; a person produces seconds.
        # Holding the verdict back keeps a stray pair from cancelling our own
        # action, and it costs the interruption this much delay. Measured in
        # milliseconds rather than blocks so the rule does not move when the
        # caller changes its block size.
        self.consecutive_other_ms = max(0, consecutive_other_ms)
        self._other_ms = 0.0
        self.reference = reference
        self.floor_rms = floor_rms
        self.residual = residual
        self.max_delay = int(max_delay_ms * SAMPLE_RATE / 1000)
        self.log: list[tuple[str, float]] = []
        self._mic: deque[int] = deque(maxlen=int(WINDOW_S * SAMPLE_RATE))

    def classify(self, pcm: bytes, *, now: float = 0.0) -> str:
        block = np.frombuffer(pcm, dtype=np.int16)
        if block.size == 0:
            return "silence"
        self._mic.extend(int(v) for v in block)
        mic = np.array(self._mic, dtype=np.float32)
        rms = float(np.sqrt(np.mean(mic ** 2)))
        if rms < self.floor_rms * 32768:
            self.log.append(("silence", rms))
            return "silence"
        if not self.reference.playing(now):
            self.log.append(("other", rms))
            return "other"
        if mic.size < int(MIN_EVIDENCE_S * SAMPLE_RATE):
            # Too short to line anything up against, and a verdict this early
            # cannot barge in anyway: the barge-in machine wants 250 ms of speech.
            self.log.append(("self", 0.0))
            return "self"
        ref = self.reference.tail(mic.size + self.max_delay)
        if ref is None:
            self.log.append(("self", rms))
            return "self"
        # Is there a whole delay's worth of our own audio behind this block? If
        # not, we have only just started speaking and the search has less room
        # than the delay it is looking for.
        full_history = ref.size >= mic.size + self.max_delay
        # Two comparisons, because a path can break one of them and not the other:
        # the waveform is exact but a resample or a room filter wrecks it, and the
        # envelope survives the filter but is coarser. Ours is whichever one can
        # explain the block; it is only somebody else when neither can.
        if self.comparison == "mel":
            mel_lag, _ = estimate_delay_mel(mic, ref, max_delay=self.max_delay)
            mel_share = unexplained_mel(mic, ref, mel_lag)
            # The leftover is the measure; the correlation is only how the delay
            # was found. Gating on the correlation as well called a block ours in
            # which nothing at all was left unexplained, which is the one thing
            # the leftover already answers.
            explains = mel_share <= self.residual
            share = mel_share
        else:
            lag, score = estimate_delay(mic, ref, max_delay=self.max_delay)
            share = unexplained(mic, ref, lag)
            env_lag, env_score = estimate_delay_env(mic, ref, max_delay=self.max_delay)
            env_share = unexplained_env(mic, ref, env_lag)
            waveform_explains = score >= 0.8 and share <= self.residual
            envelope_explains = env_score >= 0.7 and env_share <= self.residual
            explains = waveform_explains or envelope_explains
        if explains:
            verdict = "self"
        elif full_history:
            # Plenty to compare against, and our output still does not line up
            # with what was heard, so this is somebody else.
            verdict = "other"
        else:
            # Not enough history to compare yet. While we speak, the answer that
            # does not cancel our own action is ours.
            verdict = "self"
        if verdict == "other":
            self._other_ms += block.size * 1000.0 / SAMPLE_RATE
            if self._other_ms < self.consecutive_other_ms:
                # Not yet: a run shorter than the rule is not somebody else. The
                # barge-in machine's own minimum speech stays untouched; this is
                # the gate refusing to hand it a verdict it does not trust.
                self.log.append(("self", share))
                return "self"
        else:
            self._other_ms = 0.0
        self.log.append((verdict, share))
        return verdict


class PersonVoice:
    """The single place that answers "is this a person talking?".

    Everything that reacts to speech starting goes through this, so there is one
    answer in the tree and not two:

    * the barge-in machine (`voice/turns.py`, `BargeIn.user_starts_speaking`);
    * any live path that starts a turn on a speech onset, including the barge-in
      patch that cancels an in-flight action;
    * the follow-up window in `wake/session.py`, if it ever needs to tell a
      person from our own playback.

    A caller that skips this and listens to the energy detector directly will
    interrupt Drishti with Drishti's own voice. That is the bug this exists to
    prevent, so the rule is: speech starts a turn only when this says so.
    """

    def __init__(
        self,
        gate: SelfVoiceGate,
        on_person: Callable[[], None] | None = None,
        speaker: Any | None = None,
    ) -> None:
        self.gate = gate
        self.on_person = on_person
        # The gate in front of this one: is the person talking the person this machine
        # belongs to? `voice/speaker.py` answers that and says what it cannot do. None
        # means nobody is enrolled, and then this behaves exactly as it did before - a
        # television is a person to the echo gate, which is why the speaker gate exists.
        self.speaker = speaker
        self.heard_person = 0
        self.heard_self = 0
        self.heard_other_voice = 0
        # Whether the run of speech in progress has already started a turn.
        self._spoke = False
        self.verdicts: list[str] = []

    def heard(self, pcm: bytes, *, now: float = 0.0) -> str:
        """One block: 'self', 'other', 'other_voice' or 'silence'.

        `on_person` fires on 'other' - a person, and the enrolled one when a speaker gate
        is in front of this. 'other_voice' is a person this machine does not answer: the
        television, or somebody else in the room.
        """
        verdict = self.gate.classify(pcm, now=now)
        if verdict != "other":
            self.verdicts.append(verdict)
            if verdict == "self":
                self.heard_self += 1
            # A break in the speech is the end of that turn: the next voice is judged
            # from scratch rather than inheriting this one's verdict.
            self._spoke = False
            return verdict
        if self.speaker is not None:
            block_ms = len(pcm) / 2 / SAMPLE_RATE * 1000.0
            judged = self.speaker.judge(pcm, block_ms=block_ms)
            if judged == "someone_else":
                self.heard_other_voice += 1
                self.verdicts.append("other_voice")
                return "other_voice"
            if judged != "enrolled":
                # Too little speech to say whose voice this is. The turn does not start
                # yet: starting it here is how a television starts one, and the wait is
                # one short phrase rather than a wrong answer.
                self.verdicts.append(verdict)
                return verdict
        self.verdicts.append(verdict)
        self.heard_person += 1
        if self.on_person is not None and not self._spoke:
            # Once per run of speech: the gate is asked on every block, and a turn is
            # started on the first block that names him, not on each of them.
            self._spoke = True
            self.on_person()
        return verdict
    def played(self, pcm: bytes, *, now: float = 0.0) -> None:
        """What we are about to play. The gate compares the microphone against this.

        A caller that forgets to feed it is not left with a broken gate: with no
        reference nothing is ever explained, so every block is somebody else and
        the caller falls back to its own rule. That is the safe direction, and it
        is why this is a separate call rather than something the gate guesses.
        """
        self.gate.reference.play(pcm, now=now, duration_s=len(pcm) / 2 / SAMPLE_RATE)



class BargeInGate:
    """The barge-in machine, listening through the gate instead of the floor.

    This is the wire the patch and the machine should use: it takes microphone
    blocks and only tells `BargeIn` that the user started speaking when the gate
    says a person did. Nothing else in the tree should call
    `user_starts_speaking` directly, or our own voice will cancel our own action.
    """

    def __init__(self, voice: PersonVoice, barge: object) -> None:
        self.voice = voice
        self.barge = barge
        self.ignored_self = 0
        self.started = 0

    def block(self, pcm: bytes, *, now: float = 0.0, at_ms: int = 0) -> str:
        """One block of microphone audio. Returns the gate's verdict."""
        phase = getattr(getattr(self.barge, "turn", None), "phase", "idle")
        if phase != "speaking":
            # Nobody is talking, so there is nothing to interrupt and no reason to
            # spend the delay search on it.
            return "idle"
        verdict = self.voice.heard(pcm, now=now)
        if verdict == "other":
            self.started += 1
            self.barge.user_starts_speaking(at_ms=at_ms)  # type: ignore[attr-defined]
        elif verdict == "self":
            self.ignored_self += 1
        return verdict
