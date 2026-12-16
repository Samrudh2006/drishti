"""The voice pipeline: what it says about a failure, and how it reads intent.

Audio in, transcript out, and one decision about whether the speaker was talking
to the agent. The parts that can be pinned without a microphone are the reason a
transcription failed, the shape of an event, and how the probability is read.

The module is named once, so pointing VOICE at our module runs the same tests.
"""

from __future__ import annotations

import asyncio
import importlib
import os
from typing import Any

import httpx
import pytest

VOICE = os.environ.get("DRISHTI_VOICE_MODULE", "vendored.audio.voice")


def voice() -> Any:
    return importlib.import_module(VOICE)


# ------------------------------------------------------- why a transcription died


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (httpx.ConnectTimeout("slow"), "timed out"),
        (httpx.ReadTimeout("slow"), "timed out"),
        (httpx.ConnectError("refused"), "no server answered"),
        (httpx.ReadError("broken"), "network error"),
        (RuntimeError("the server said HTTP 503 here"), "HTTP 503"),
        (RuntimeError("no API key for STT openai:x"), "no API key"),
        (RuntimeError("something else entirely"), "RuntimeError"),
        (ValueError("bad"), "ValueError"),
    ],
)
def test_a_failed_transcription_gets_a_short_reason(error: BaseException, reason: str) -> None:
    assert voice().stt_failure_reason(error) == reason


def test_the_reason_never_repeats_what_the_server_said() -> None:
    """The provider's text can hold a key or a whole page; the reason is a code."""
    reason = voice().stt_failure_reason(RuntimeError("HTTP 401 for key sk-secret-value"))
    assert reason == "HTTP 401"
    assert "secret" not in reason


# ------------------------------------------------------------------ the events


def test_an_event_says_what_happened_and_when() -> None:
    event = voice().VoiceEvent(kind="partial", text="open the settings", t=1.5)
    assert (event.kind, event.text, event.t) == ("partial", "open the settings", 1.5)
    assert (event.probability, event.stt_ms, event.decide_ms) == (None, 0.0, 0.0)


def test_the_two_failures_are_told_apart() -> None:
    """Speech heard but not transcribed is not the same as silence, or speech
    meant for someone else."""
    assert issubclass(voice().TranscriptionFailed, RuntimeError)
    assert issubclass(voice().VoiceDecisionFailed, RuntimeError)


def test_the_partial_question_asks_whether_the_request_is_complete() -> None:
    question = voice().INTENT_COMPLETE
    assert question.name == "intent_complete"
    assert question.kind == "predicate"
    assert "complete, actionable request" in question.instructions


# --------------------------------------------------------------- reading intent


class Answer:
    def __init__(self, probability: float | None) -> None:
        self.probability = probability


class Decider:
    def __init__(self, probabilities: list[float | None], fail: bool = False) -> None:
        self.probabilities = probabilities
        self.fail = fail
        self.calls = 0

    async def decide(self, questions: Any, text: str = "") -> list[Answer]:
        self.calls += 1
        if self.fail:
            raise RuntimeError("the decider is down")
        return [Answer(p) for p in self.probabilities[: len(questions)]]


def pipeline(decider: Any) -> Any:
    return voice().VoicePipeline(stt=object(), decider=decider)


def test_with_no_decider_everything_is_taken_as_addressed() -> None:
    probability, ms = asyncio.run(pipeline(None)._addressed("open the settings"))
    assert probability == 1.0
    assert ms == 0.0


def test_a_partial_is_read_for_both_questions_and_the_lower_one_wins() -> None:
    decider = Decider([0.9, 0.4])
    probability, _ = asyncio.run(pipeline(decider)._addressed("open the settings", partial=True))
    assert decider.calls == 1
    assert probability == 0.4, "act early only once the request is clear as well as addressed"


def test_a_final_is_read_for_one_question() -> None:
    decider = Decider([0.8, 0.1])
    probability, _ = asyncio.run(pipeline(decider)._addressed("open the settings"))
    assert probability == 0.8


def test_a_decider_that_answers_without_a_probability_says_nothing() -> None:
    probability, _ = asyncio.run(pipeline(Decider([None]))._addressed("hello"))
    assert probability is None


def test_a_decider_that_fails_does_not_fail_the_utterance() -> None:
    probability, ms = asyncio.run(pipeline(Decider([0.9], fail=True))._addressed("hello"))
    assert probability is None
    assert ms >= 0.0
