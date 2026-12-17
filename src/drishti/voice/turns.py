"""Turns: barge-in, a false interruption, and generation that stops short of acting.

Two ideas from the neighbours, written our own way:

* **Barge-in is a cancel, not a queue** (pipecat). When the user starts talking while
  the assistant is talking, the speech in flight stops. Waiting for the sentence to
  finish is the thing that makes a voice assistant feel deaf.
* **A false interruption resumes, and preemptive work stops short of acting**
  (livekit/agents). A cough, a door, or a single "hmm" is not an instruction: the
  sentence resumes where it stopped, and nothing is planned from it. And when a
  partial transcript is enough to start thinking, it is not enough to start *doing*:
  the plan is held until the transcript is final, and thrown away if the final says
  something else.

Everything here is a pure state machine over events, with the clock injected, so the
whole thing is tested without a microphone or a speaker.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Sequence

# Speech shorter than this while the assistant talks is a blip, not an interruption.
MIN_BARGE_MS = 250

# Words that are not an instruction on their own: noise, acknowledgement, filler.
_NOT_AN_INSTRUCTION = frozenset(
    """
    hmm hmmm mm mhm ah oh uh um eh ok okay yeah yep right sure haan avunu sare
    theek thik acha achha arre arey
    """.split()
)

# How much of the early plan survives: below this, the partial was a different
# sentence and the plan is thrown away.
MIN_OVERLAP = 0.5


@dataclass
class Turn:
    """One exchange: the user speaks, the assistant answers, and either may cut in."""

    phase: str = "idle"  # idle | listening | speaking
    started_at_ms: int = 0
    speech_started_at_ms: int = 0
    interrupted: bool = False
    resumed: int = 0
    cancelled: int = 0
    resume_text: str = ""
    early_plan: str = ""

    def speaking(self) -> bool:
        return self.phase == "speaking"


@dataclass
class BargeIn:
    """Watches for the user speaking over the assistant, and decides what it meant.

    `cancel` is what stops the in-flight speech; `resume` is what continues it from
    where it stopped. Both are injected, so the decisions are testable on their own.
    """

    cancel: Callable[[], None] = lambda: None
    resume: Callable[[str], None] = lambda text: None
    min_barge_ms: int = MIN_BARGE_MS
    turn: Turn = field(default_factory=Turn)
    log: list[str] = field(default_factory=list)

    # -- the assistant ------------------------------------------------------

    def assistant_starts_speaking(self, *, at_ms: int = 0, text: str = "") -> None:
        self.turn.phase = "speaking"
        self.turn.started_at_ms = at_ms
        self.turn.speech_started_at_ms = 0
        self.turn.resume_text = text
        self.log.append("speaking")

    def assistant_stops_speaking(self, *, at_ms: int = 0) -> None:
        self.turn.phase = "idle"
        self.turn.speech_started_at_ms = 0
        self.log.append("idle")

    # -- the user -----------------------------------------------------------

    def user_starts_speaking(self, *, at_ms: int = 0) -> bool:
        """Returns True when this actually interrupted the assistant."""
        if self.turn.phase == "speaking":
            self.turn.speech_started_at_ms = at_ms
            self.turn.interrupted = True
            self.turn.phase = "listening"
            self.log.append("user started over the assistant")
            return True
        self.turn.phase = "listening"
        self.turn.speech_started_at_ms = at_ms
        return False

    def user_stops_speaking(self, transcript: str, *, at_ms: int = 0) -> str:
        """What the interruption meant: 'act', 'resume' or 'nothing'."""
        self.turn.phase = "idle"
        text = " ".join((transcript or "").split())
        spoke_for = at_ms - self.turn.speech_started_at_ms
        interrupted = self.turn.interrupted
        self.turn.interrupted = False
        self.turn.speech_started_at_ms = 0

        if not interrupted:
            return "act" if text else "nothing"

        if spoke_for < self.min_barge_ms:
            self._resume("too short to be an interruption")
            return "resume"
        if not text:
            self._resume("nothing was said")
            return "resume"
        if _is_noise(text):
            self._resume("that was noise, not an instruction")
            return "resume"
        # A real interruption: the sentence does not resume, and the words become the
        # next instruction.
        self.log.append("interrupted with words")
        return "act"

    def _resume(self, why: str) -> None:
        """The interruption was not an instruction.

        Nothing is planned from it and nothing is restarted. "Resume" is not
        "re-speak": there is no stop or flush message in the protocol and the
        client has no speech of its own, so the words already played stay played,
        the caller's resume hook lets the same turn carry on, and the transcript
        stays on screen for the person to read.
        """
        self.turn.resumed += 1
        self.log.append(f"resumed: {why}")
        self.resume(self.turn.resume_text)

    # -- cancelling speech --------------------------------------------------

    def cancel_speech(self) -> None:
        """Stop the speech in flight. Called once per interruption, never twice."""
        self.turn.cancelled += 1
        self.log.append("cancelled speech")
        self.cancel()


# ---------------------------------------------------------------------------
# Preemptive generation, which stops short of acting
# ---------------------------------------------------------------------------


def _words(text: str) -> list[str]:
    return [word for word in text.lower().split() if word]


def _is_noise(text: str) -> bool:
    words = _words(text)
    if not words:
        return True
    return all(word.strip(".,!?") in _NOT_AN_INSTRUCTION for word in words)


def overlap(partial: str, final: str) -> float:
    """How much of the partial survived into the final, 0..1."""
    early = set(_words(partial))
    if not early:
        return 0.0
    late = set(_words(final))
    return len(early & late) / float(len(early))


@dataclass
class Preemptive:
    """Start thinking on a partial, but never start doing.

    A plan built on a partial transcript is held; it is released only when the
    transcript is final and still says the same thing. Otherwise it is thrown away,
    which is cheaper than acting on half a sentence.
    """

    plan: Callable[[str], str]
    hold: str = ""
    planned_for: str = ""
    released: int = 0
    discarded: int = 0
    acted: int = 0

    def partial(self, text: str) -> str:
        """Plan from what has been heard so far. The plan is not acted on."""
        if len(_words(text)) < 2:
            return ""
        self.planned_for = text
        self.hold = self.plan(text)
        return self.hold

    def final(self, text: str) -> str:
        """The final transcript: keep the early plan if it still fits, else plan again."""
        if self.hold and overlap(self.planned_for, text) >= MIN_OVERLAP:
            self.released += 1
            return self.hold
        if self.hold:
            self.discarded += 1
        self.hold = ""
        self.planned_for = text
        return self.plan(text)

    def act(self, plan: str) -> str:
        """Only a plan that came out of a final transcript may be carried out."""
        if not plan:
            return "nothing to do"
        self.acted += 1
        return plan


def is_instruction(transcript: str) -> bool:
    """Is there anything here to act on? Noise and fillers are not."""
    return not _is_noise(transcript)


def summarise(turns: Sequence[Turn]) -> str:
    """One line about what happened across a session, for the log."""
    if not turns:
        return "no turns"
    interrupted = sum(1 for turn in turns if turn.cancelled)
    resumed = sum(turn.resumed for turn in turns)
    return f"{len(turns)} turns, {interrupted} interrupted, {resumed} resumed"
