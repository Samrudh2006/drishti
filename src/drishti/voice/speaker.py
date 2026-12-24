"""Is the person talking the person this machine belongs to?

`voice/echo.py` answers a different question: "is this a person or our own voice coming
back". It is right about that and it says plainly what it cannot do - music or noise we
did not play counts as a person. So does a television. This is the gate in front of it:
it asks whether the speech the microphone heard is the enrolled speaker, and a turn starts
on their voice only.

What it is not
--------------
Not a security control. It separates voices by their long-term spectrum, which is enough
to tell one person in a room from another and from a television at normal volume, and it
cannot tell the enrolled person from a recording of them, or from somebody who sounds very
like them. It is a "do not answer the television" rule, and the file says so where a person
can read it rather than leaving the claim implied.

No real-corpus measurement exists yet. The tests use synthesised blocks with different
spectra, which proves the mechanism and the wiring and proves nothing about accuracy on a
microphone. The number that would make this a claim - what fraction of another person's
speech is refused and what fraction of his own is kept, on a corpus with his voice, other
voices, television audio and our own echo - needs clips from him, and until it exists the
honest statement is that the mechanism is built and its accuracy is unmeasured.

Why the evidence is a spectrum and not a model
----------------------------------------------
A speaker-embedding model would be better and it would be another download, another
licence and another thing that can fail on a machine with no model installed. The product
already has a rule for that: nothing on the voice path may need a model to start. So this
compares band energies, it runs in microseconds on one block, and it says "not sure" when
it has too little speech to judge rather than guessing.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

SAMPLE_RATE = 16000
# Eight bands is enough to separate one voice from another in a room and cheap enough to
# run on every block. More bands would need more speech before a verdict, which is the
# wait a person feels when they start talking.
BANDS = 8
# A block quieter than this is silence, not a voice to judge: the same floor the echo gate
# uses, in the same units.
FLOOR_RMS = 0.004
# How alike two fingerprints have to be to call them the same speaker. Cosine similarity
# on band energies: 0.97 is a conservative line, so a different person is refused rather
# than admitted, and "not sure" is allowed through so the gate can never lock him out.
SAME_SPEAKER = 0.97
# How much speech in a row has to disagree before the gate says it is somebody else. The
# echo gate holds its verdict back for 480 ms for the same reason: one stray block must
# not refuse the person, and a sentence from another voice is seconds long.
CONSECUTIVE_MS = 600
# The off switch. A gate that will not let him talk to his own assistant is worse than a
# television answer, so it can be turned off with one word and the sentence it prints says
# which way it is set.
ENV_SWITCH = "DRISHTI_SPEAKER_GATE"

ENROLLED = "enrolled"
SOMEONE_ELSE = "someone_else"
NOT_SURE = "not_sure"


def fingerprint(pcm: bytes) -> np.ndarray | None:
    """A voice's long-term shape: band energies, mean-removed and unit length.

    None when there is nothing to judge - an empty block, or one below the silence floor -
    so a caller can tell "not this speaker" from "no evidence at all".
    """
    block = np.frombuffer(pcm, dtype=np.int16)
    if block.size < BANDS * 8:
        return None
    signal = block.astype(np.float32) / 32768.0
    if float(np.sqrt(np.mean(signal**2))) < FLOOR_RMS:
        return None
    # One FFT over the whole block: the average spectrum of the speech in it, which is
    # the part of a voice that does not change with the words being said.
    spectrum = np.abs(np.fft.rfft(signal * np.hanning(signal.size)))
    edges = np.linspace(0, spectrum.size, BANDS + 1).astype(int)
    bands = np.array([float(np.mean(spectrum[edges[i] : max(edges[i] + 1, edges[i + 1])])) for i in range(BANDS)])
    bands = np.log1p(bands)
    centred = bands - float(np.mean(bands))
    length = float(np.linalg.norm(centred))
    if length <= 0.0:
        return None
    return centred / length


@dataclass
class Enrolment:
    """The enrolled speaker's average fingerprint, and how much speech it came from."""

    vector: list[float]
    blocks: int
    source: str = ""

    @classmethod
    def from_blocks(cls, blocks: list[bytes], *, source: str = "") -> Enrolment:
        prints = [print_ for print_ in (fingerprint(block) for block in blocks) if print_ is not None]
        if not prints:
            raise ValueError("no speech in those blocks: there is nothing to enrol")
        average = np.mean(np.array(prints), axis=0)
        length = float(np.linalg.norm(average))
        if length <= 0.0:
            raise ValueError("the blocks cancel out: there is no voice in them")
        return cls(vector=(average / length).tolist(), blocks=len(prints), source=source)

    def array(self) -> np.ndarray:
        return np.array(self.vector, dtype=np.float32)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"vector": self.vector, "blocks": self.blocks, "source": self.source}, indent=2),
            encoding="utf-8",
        )

    @classmethod
    def load(cls, path: Path) -> Enrolment:
        raw = json.loads(path.read_text(encoding="utf-8"))
        vector = [float(value) for value in raw["vector"]]
        if len(vector) != BANDS:
            raise ValueError(f"this profile has {len(vector)} bands and this build reads {BANDS}")
        return cls(vector=vector, blocks=int(raw.get("blocks") or 0), source=str(raw.get("source") or ""))


def profile_path() -> Path:
    """Where the enrolled voice lives: beside the rest of this machine's own state."""
    root = Path(os.environ.get("DRISHTI_HOME") or Path.home() / ".drishti")
    return root / "voice-profile.json"


def switched_off() -> bool:
    return (os.environ.get(ENV_SWITCH) or "").strip().lower() in {"off", "0", "no", "false"}


@dataclass
class SpeakerGate:
    """Which voice this is, for the blocks a person is speaking.

    Answers `enrolled`, `someone_else` or `not_sure`. `not_sure` is the answer whenever
    there is too little speech, no enrolment, or the gate is switched off - and it is
    treated as "let it through", because a gate that refuses him is the worse failure.
    """

    enrolment: Enrolment | None = None
    same_speaker: float = SAME_SPEAKER
    consecutive_ms: int = CONSECUTIVE_MS
    verdicts: list[str] = field(default_factory=list)
    _else_ms: float = 0.0

    @property
    def active(self) -> bool:
        return self.enrolment is not None and not switched_off()

    def judge(self, pcm: bytes, *, block_ms: float = 0.0) -> str:
        if not self.active:
            return NOT_SURE
        print_ = fingerprint(pcm)
        if print_ is None:
            return NOT_SURE
        assert self.enrolment is not None
        similarity = float(np.dot(print_, self.enrolment.array()))
        if similarity >= self.same_speaker:
            self._else_ms = 0.0
            self.verdicts.append(ENROLLED)
            return ENROLLED
        # Below the line: hold the verdict until enough speech in a row agrees, so a
        # single odd block cannot refuse the person. Measured in milliseconds rather than
        # blocks so the rule does not move when a caller changes its block size.
        self._else_ms += block_ms
        if self._else_ms >= self.consecutive_ms:
            self.verdicts.append(SOMEONE_ELSE)
            return SOMEONE_ELSE
        self.verdicts.append(NOT_SURE)
        return NOT_SURE

    def reset(self) -> None:
        self._else_ms = 0.0


def load_gate(*, path: Path | None = None) -> SpeakerGate:
    """The gate this machine should use: enrolled, or inert when nothing is enrolled."""
    target = path or profile_path()
    if switched_off():
        return SpeakerGate(enrolment=None)
    try:
        enrolment = Enrolment.load(target)
    except (OSError, ValueError, KeyError):
        return SpeakerGate(enrolment=None)
    return SpeakerGate(enrolment=enrolment)


def as_dict(gate: SpeakerGate) -> dict[str, Any]:
    """What a status line can say about the gate without guessing."""
    return {
        "active": gate.active,
        "switched_off": switched_off(),
        "enrolled_blocks": gate.enrolment.blocks if gate.enrolment is not None else 0,
        "same_speaker": gate.same_speaker,
        "consecutive_ms": gate.consecutive_ms,
    }
