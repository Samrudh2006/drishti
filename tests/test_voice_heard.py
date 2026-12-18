"""What the pipeline heard, kept even when nothing was addressed to the agent.

The decider answers whether an utterance was addressed to us. It does not answer whether the
recogniser worked, and a check that wants the second must not have to infer it from the first
- which is what the packaged-brain Telugu check had to do, and could not.
"""

from __future__ import annotations

import asyncio

from drishti.audio.voice import VoicePipeline


class _STT:
    name = "swanada:te"

    async def transcribe(self, pcm: bytes, rate: int) -> str:
        return "నమస్తే డ్రిష్టి"


class _Decider:
    async def decide(self, questions: object, text: str = "") -> dict[str, object]:
        return {}


def test_a_transcript_is_recorded_by_the_pipeline_itself() -> None:
    """The record is the recogniser's output, not the decider's verdict."""
    pipe = VoicePipeline(_STT(), _Decider())  # type: ignore[arg-type]
    pipe._fired = True  # a decision was already made, so _final does not ask again
    asyncio.run(pipe._final(b"\x00\x00" * 160, 16000, 0.0))
    assert pipe.heard == ["నమస్తే డ్రిష్టి"]
