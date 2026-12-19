"""The loop the user actually feels: hold, talk, release, see, act.

Everything else in this tree is a piece; this is the piece that joins them, and
it joins them in the order the user experiences them:

    key down -> pill listening -> microphone blocks -> partials -> key up
             -> final transcript -> pill "Got it." -> split into tasks
             -> pill plan -> each task runs -> pill stopped/idle

The order matters for one reason: the transcript is shown *before* anything acts
on it. A wrong transcription has to be visible while it is still harmless.

Every part is injected - the microphone, the recogniser, the pill and the thing
that runs a goal - so the whole loop is exercised here with fakes, and the same
loop runs on Windows with the real ones.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from .intent import Intent, classify, refusal, should_act
from .pill.model import PillModel
from .tasks import split_tasks
from .voice.stream import StreamingTranscriber, Transcript


@dataclass
class RolloverPolicy:
    """When to start fresh. Long sessions decay; the queue must not decay with them."""

    max_utterances: int = 40
    max_seconds: float = 900.0


@dataclass
class LiveStats:
    utterances: int = 0
    acted: int = 0
    failed: int = 0
    blocked: int = 0
    refused: int = 0
    # Questions about the screen that were answered instead of refused. Counted apart
    # from `refused` because they are the opposite outcome: one is work the gate held
    # back, the other is the half of the product that answers.
    answered: int = 0
    deferred: int = 0
    rollovers: int = 0
    carried: int = 0
    last_transcript: str = ""
    last_error: str | None = None


# Below this, the recogniser's own answer about the language is a guess.
UNSURE_BELOW = 0.5


class LiveSession:
    """One conversation: hold to talk, release to act."""

    def __init__(
        self,
        *,
        transcriber: StreamingTranscriber,
        run_goal: Callable[..., dict[str, Any]],
        pill: PillModel | None = None,
        split: Callable[[str], list[str]] = split_tasks,
        on_paint: Callable[[PillModel], None] | None = None,
        clock: Callable[[], float] | None = None,
        transcriber_factory: Callable[[], StreamingTranscriber] | None = None,
        policy: RolloverPolicy | None = None,
        answer: Callable[[str], str] | None = None,
    ) -> None:
        self.transcriber = transcriber
        self.run_goal = run_goal
        # What answers a question instead of a task, when this machine has a model for
        # it (`screenanswer`). A callable returning one sentence, or "" for "nothing to
        # say": the loop never asks it to act and never treats its words as a plan.
        self.answer = answer
        self.pill = pill or PillModel()
        self.split = split
        self.on_paint = on_paint
        self._clock = clock or time.monotonic
        self._transcriber_factory = transcriber_factory
        self.policy = policy or RolloverPolicy()
        self.started_at = self._clock()
        self._utterances_since = 0
        # What the recogniser said this utterance was, for the planner. Empty until
        # an utterance arrives with an answer; never a guess from the config.
        self.language = ""
        self.stats = LiveStats()
        self.last_intent: Intent | None = None
        # Every utterance, with what the gate decided and why. When he tests in
        # Telugu this is what shows what happened, rather than a guess after it.
        self.intent_log: list[dict[str, Any]] = []
        self.history: list[tuple[str, str]] = []
        self._held = False
        self._stopped = False
        self._finals: list[Transcript] = []

    # -- painting ----------------------------------------------------------

    def paint(self) -> PillModel:
        if self.on_paint is not None:
            self.on_paint(self.pill)
        return self.pill

    def _note(self, kind: str, text: str = "") -> None:
        self.history.append((kind, text))

    def _log_intent(self, transcript: str, intent: Intent) -> None:
        self.intent_log.append(
            {
                "at_ms": round((self._clock() - self.started_at) * 1000),
                "text": transcript,
                "kind": intent.kind,
                "confidence": round(intent.confidence, 2),
                "language": intent.language,
                "reason": intent.reason,
                "acted": should_act(intent),
            }
        )

    # -- the key -----------------------------------------------------------

    def hold_started(self, *, muted: bool = False) -> PillModel:
        """The talk key went down: the pill shows it is listening."""
        self._held = True
        self._stopped = False
        self._finals = []
        self.language = ""
        self.pill.set_muted(muted)
        if muted:
            return self.paint()
        self.pill.listening()
        self._note("hold")
        return self.paint()

    def hold_released(self) -> list[Transcript]:
        """The key came up: close the utterance and take its final transcript."""
        self._held = False
        transcripts, self._finals = self._finals, []
        final = self.transcriber.flush()
        if final is not None:
            transcripts.append(final)
        return transcripts

    def push_audio(self, pcm: bytes) -> list[Transcript]:
        """Microphone blocks in: partials come out and the waveform moves."""
        if not self._held:
            return []
        transcripts = self.transcriber.push(pcm)
        for transcript in transcripts:
            if transcript.final:
                # A final can arrive from the detector before the key comes up.
                self._finals.append(transcript)
                continue
            # A partial is shown as it arrives, so the user sees it hearing them.
            self.pill.heard(transcript.text)
            self._note("partial", transcript.text)
        if transcripts:
            self.paint()
        return transcripts

    def level(self, rms: float) -> None:
        """One microphone level, for the waveform."""
        if self._held and self.pill.phase == "listen":
            self.pill.level(rms)

    # -- the act -----------------------------------------------------------

    def heard(self, transcript: str) -> PillModel:
        """Show the transcript, then split it into the tasks it names."""
        self.stats.last_transcript = transcript
        self.pill.heard(transcript)
        self._note("heard", transcript)
        return self.paint()

    def act(self, transcript: str) -> list[dict[str, Any]]:
        """Run every task the sentence named, in order, painting as it goes."""
        if self._stopped:
            self.stats.blocked += 1
            return []
        # The gate comes first: a rhetorical question that names a button must
        # never reach the queue. This is the failure a tester hit with OBS.
        intent = classify(transcript)
        self.last_intent = intent
        self._log_intent(transcript, intent)
        if not should_act(intent):
            # A question is answered when this machine can answer it, and refused in
            # words when it cannot. The order matters: the refusal is what a person
            # already gets, so it is the fallback rather than the first answer.
            if intent.kind == "question" and self.answer is not None:
                said = ""
                try:
                    said = str(self.answer(transcript) or "")
                except Exception as exc:  # noqa: BLE001 - a failed answer is a sentence
                    said = f"I could not answer that ({type(exc).__name__})."
                if said:
                    self.stats.answered += 1
                    self.pill.say(said)
                    self._note("answered", said[:120])
                    self.paint()
                    return []
            self.stats.refused += 1
            self.pill.say(refusal(intent))
            self._note("refused", intent.kind)
            self.paint()
            return []
        goals = [goal for goal in self.split(transcript) if goal.strip()]
        if not goals:
            self.pill.stopped("nothing to do")
            self.paint()
            return []
        if len(goals) > 1 and self._held:
            # More than one task and the user is still talking: show the whole
            # queue and wait for the end of the utterance. Acting on clause one
            # while clauses two and three are still coming is how work gets lost.
            self.stats.deferred += 1
            self.pill.plan(goals)
            self._note("deferred", f"{len(goals)} tasks")
            self.paint()
            return []
        self.stats.utterances += 1
        self._utterances_since += 1
        self.pill.plan(goals)
        self.paint()
        results: list[dict[str, Any]] = []
        for index, goal in enumerate(goals):
            if self.pill.phase != "plan":
                self.stats.blocked += 1
                break
            try:
                result = self.run_goal(goal, language=self.language)
            except Exception as exc:  # one failed task must not end the session
                result = {"ok": False, "summary": f"{type(exc).__name__}: {exc}", "steps": 0}
            results.append(result)
            ok = bool(result.get("ok", True))
            self.pill.step_done(index, failed=not ok)
            if ok:
                self.stats.acted += 1
            else:
                self.stats.failed += 1
                self.stats.last_error = str(result.get("summary") or "")
            self.paint()
        # The finished plan stays on screen, marked done, until the next hold.
        return results

    # -- the rollover ------------------------------------------------------

    def needs_rollover(self) -> bool:
        """True when this session has run long enough to be worth replacing."""
        if self._utterances_since >= self.policy.max_utterances:
            return True
        return (self._clock() - self.started_at) >= self.policy.max_seconds

    def pending(self) -> list[str]:
        """The steps that have not finished, in order."""
        return [step.text for step in self.pill.steps if step.state in ("pending", "running")]

    def rollover(self) -> list[str]:
        """Start fresh, carrying the queue and the counts. Returns what was carried."""
        carried = self.pending()
        if self._transcriber_factory is not None:
            # A fresh recogniser, because the old one is what decayed.
            self.transcriber = self._transcriber_factory()
        self.pill = PillModel()
        if carried:
            self.pill.plan(carried)
        self.started_at = self._clock()
        self._utterances_since = 0
        self._held = False
        self._stopped = False
        self.stats.rollovers += 1
        self.stats.carried += len(carried)
        self._note("rollover", f"carried {len(carried)}")
        self.paint()
        return carried

    def stop(self, reason: str = "you stopped it") -> PillModel:
        """The stop control: nothing further runs."""
        self._stopped = True
        self.pill.stopped(reason)
        self._note("stopped", reason)
        return self.paint()

    def run_utterance(
        self, transcript: str, *, confidence: float = 1.0, language: str = ""
    ) -> list[dict[str, Any]]:
        """The whole second half in one call: show it, then act on it.

        A final the recogniser was not sure about is shown, not acted on: a
        confident wrong transcript is the failure this whole layer exists to
        avoid, and one sentence that mixes two languages is exactly where a
        recogniser's own answer is least trustworthy.
        """
        if confidence < UNSURE_BELOW:
            self.pill.say("Not sure I heard that. Say it again?")
            self._note("unsure", f"confidence {confidence:.2f}: {transcript[:80]}")
            self.paint()
            return []
        # The recogniser's own answer for this utterance, kept so the planner can be
        # told what language the person is speaking. It is not the config's value:
        # the config says what was set, this says what was heard.
        if language:
            self.language = language
        intent = classify(transcript)
        if not should_act(intent):
            # Nothing is shown as "Got it." when nothing is going to happen.
            return self.act(transcript)
        self.heard(transcript)
        return self.act(transcript)

    def handle_audio(self, blocks: Sequence[bytes]) -> list[dict[str, Any]]:
        """Hold, feed blocks, release, then act - the whole loop, for tests and demos."""
        self.hold_started()
        for block in blocks:
            self.push_audio(block)
            self.level(self.transcriber.vad.config.min_rms / 32768.0 * 2)
        transcripts = self.hold_released()
        last = next((t for t in transcripts if t.final), None)
        final = last.text if last is not None else ""
        if not final:
            # A chain that refused the language has no text and one sentence to say.
            # Holding here would swallow the only explanation the person gets, which
            # is exactly the failure the refusal exists to end.
            backend: object = getattr(self.transcriber, "backend", None)
            note = str(getattr(backend, "last_note", "") or "")
            if note:
                self.pill.say(note)
                setattr(backend, "last_note", "")  # noqa: B010 - the backend is duck-typed
            else:
                self.pill.hold()
            self.paint()
            return []
        return self.run_utterance(
            final,
            confidence=last.confidence if last is not None else 1.0,
            language=last.language if last is not None else "",
        )


@dataclass
class LiveRecord:
    """What a session did, for the log and for `drishti live --report`."""

    transcripts: list[str] = field(default_factory=list)
    results: list[dict[str, Any]] = field(default_factory=list)
    stats: LiveStats = field(default_factory=LiveStats)
