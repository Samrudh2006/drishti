"""Which action kinds may start before the utterance ends.

Starting on a partial transcript is what makes the product feel fast, and it is also
how a half-finished sentence gets acted on. The list that decides is small and ours,
and these tests hold both halves of that: the kinds on it start, and everything else
waits for the final transcript - including the two that must never start early, typing
into whatever has focus and a key chord nobody named.

The last two tests run the pipeline itself, because the list is only worth having if a
partial that fails it does not reach the callback that starts a task.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from drishti.audio import voice
from drishti.engine import early


# ------------------------------------------------------------------- the list


def test_the_list_is_short_and_names_only_what_is_reversible() -> None:
    assert early.EARLY_KINDS == {"scroll", "repeat", "open"}


def test_no_typing_or_clicking_kind_is_on_the_list() -> None:
    for kind in ("type", "click", "element", "transform"):
        assert kind not in early.EARLY_KINDS


# ----------------------------------------------------------- what may start early


@pytest.mark.parametrize("said", ["scroll down", "scroll up 2 notches", "scroll down a page"])
def test_scrolling_may_start_early(said: str) -> None:
    assert early.may_start_early(said).ok


def test_opening_may_start_early() -> None:
    assert early.may_start_early("open Notepad").ok


def test_a_named_shortcut_may_start_early() -> None:
    verdict = early.may_start_early("undo")
    assert verdict.ok and verdict.kind == "press"


def test_a_browser_shortcut_needs_to_know_the_app() -> None:
    assert not early.may_start_early("find").ok
    assert early.may_start_early("find", app="Google Chrome").ok


# --------------------------------------------------------- what must wait


def test_typing_waits_for_the_whole_sentence() -> None:
    verdict = early.may_start_early('type "my password"')
    assert not verdict.ok
    assert verdict.why


def test_a_click_waits_for_the_whole_sentence() -> None:
    assert not early.may_start_early("click").ok


def test_a_numbered_control_waits_for_the_whole_sentence() -> None:
    verdict = early.may_start_early("click 3")
    assert not verdict.ok and verdict.kind == "element"


def test_a_raw_key_chord_waits_because_it_can_quit_or_delete() -> None:
    for chord in ("press control+q", "press delete", "press cmd+a"):
        verdict = early.may_start_early(chord)
        assert not verdict.ok, chord
        assert "chord" in verdict.why


def test_a_sentence_the_grammar_does_not_own_never_starts_early() -> None:
    verdict = early.may_start_early("delete everything on my desktop")
    assert not verdict.ok
    assert "whole sentence" in verdict.why


def test_nothing_said_is_not_an_action() -> None:
    assert not early.may_start_early("   ").ok


# ------------------------------------------------------ the pipeline, end to end


class Event:
    def __init__(self, kind: str, pcm: bytes = b"") -> None:
        self.kind = kind
        self.pcm = pcm


class ScriptedVAD:
    """A VAD that does exactly what the chunk marker says."""

    def __init__(self, rate: int) -> None:
        self.rate = rate

    def feed(self, pcm: bytes, emit_speech: bool = False) -> list[Event]:
        marker = pcm.decode()
        if marker == "start":
            return [Event("start")]
        if marker == "speech":
            return [Event("speech", b"pcm")]
        if marker == "end":
            return [Event("end", b"pcm")]
        return []

    def flush(self) -> list[Event]:
        return []


class STT:
    def __init__(self, transcripts: list[str]) -> None:
        self.transcripts = transcripts
        self.calls = 0

    async def transcribe(self, pcm: bytes, rate: int) -> str:
        text = self.transcripts[min(self.calls, len(self.transcripts) - 1)]
        self.calls += 1
        return text


class Answer:
    def __init__(self, probability: float) -> None:
        self.probability = probability


class Decider:
    async def decide(self, questions: Any, text: str = "") -> list[Answer]:
        return [Answer(1.0) for _ in questions]


async def chunks() -> Any:
    for marker in (b"start", b"speech"):
        yield marker, 16000
    # The partial is transcribed and judged off the loop: give it the moment it needs
    # before the utterance ends, or the test measures the cancel rather than the rule.
    await asyncio.sleep(0.05)
    yield b"end", 16000


def run_pipeline(transcripts: list[str], monkeypatch: Any) -> tuple[list[str], list[Any]]:
    monkeypatch.setattr(voice, "EnergyVAD", ScriptedVAD)
    started: list[str] = []
    pipe = voice.VoicePipeline(
        stt=STT(transcripts),
        decider=Decider(),
        partial_every_s=0.0,
        min_words_for_intent=1,
        on_intent=lambda text: started.append(text),
        on_final=lambda text: None,
    )
    events = asyncio.run(pipe.run(chunks()))
    return started, events


def test_a_partial_that_may_start_early_starts_the_task(monkeypatch: Any) -> None:
    started, events = run_pipeline(["scroll down", "scroll down"], monkeypatch)
    assert started == ["scroll down"]
    assert any(event.kind == "intent" for event in events)


def test_a_partial_that_may_not_start_early_waits_and_is_recorded(monkeypatch: Any) -> None:
    started, events = run_pipeline(['type "my password"', 'type "my password"'], monkeypatch)
    assert any(event.kind == "held" for event in events), [event.kind for event in events]
    # The final transcript still starts the task, once, and with the whole sentence.
    assert started == ['type "my password"']
