"""The streaming transcriber's own behaviour, with the model taken out.

`tests/test_streaming_asr.py` exists because the streaming path has one job a
batch call does not: it must publish text as audio arrives, once per chunk, and
never twice for the same audio. That is a property of this module and not of the
checkpoint, so it is tested against a scripted decoder - no model, no audio
files, no clock.
"""

from __future__ import annotations

import numpy as np

from drishti.audio.streaming_asr import Partial, StreamingConfig, StreamingTranscriber

RATE = 16000


def chunk(seconds: float) -> np.ndarray:
    return np.zeros(int(seconds * RATE), dtype=np.float32)


def make(script: list[str], chunk_seconds: float = 2.0) -> tuple[StreamingTranscriber, list[str | None]]:
    """A transcriber whose decoder answers from `script`, one entry per decode."""
    prompts: list[str | None] = []
    answers = list(script)

    def transcribe(_window: np.ndarray, prompt: str | None) -> tuple[str, float]:
        prompts.append(prompt)
        return answers.pop(0), 0.5

    config = StreamingConfig(model="unused", chunk_seconds=chunk_seconds, carry_seconds=0.0, transcribe=transcribe)
    return StreamingTranscriber(config), prompts


def test_nothing_is_decoded_before_a_chunk_of_audio():
    transcriber, _prompts = make(["first"])
    transcriber.push(chunk(1.0))
    assert transcriber.ready() is False
    assert transcriber.decode() is None


def test_each_chunk_is_published_once_and_in_order():
    transcriber, _prompts = make(["one", "two"])
    transcriber.push(chunk(2.0))
    first = transcriber.decode()
    assert first is not None and first.text == "one"
    transcriber.push(chunk(2.0))
    second = transcriber.decode()
    assert second is not None and second.text == "one two"
    # Nothing is left in the buffer, so the finish is the same text, marked final.
    final = transcriber.finish()
    assert final.text == "one two" and final.is_final is True


def test_audio_is_not_decoded_twice():
    """The bug this guards: a chunk decoded again and appended again."""
    transcriber, _prompts = make(["hello", "hello"])
    transcriber.push(chunk(2.0))
    transcriber.decode()
    # No new audio arrived, so there is nothing to decode and nothing to repeat.
    assert transcriber.decode() is None
    assert transcriber.finish().text == "hello"


def test_the_published_text_is_the_prompt_for_the_next_chunk():
    transcriber, prompts = make(["మొదటి", "రెండవ"])
    transcriber.push(chunk(2.0))
    transcriber.decode()
    transcriber.push(chunk(2.0))
    transcriber.decode()
    assert prompts[0] is None
    assert prompts[1] == "మొదటి"


def test_a_silent_chunk_adds_no_text_and_no_double_space():
    transcriber, _prompts = make(["", "word"])
    transcriber.push(chunk(2.0))
    assert transcriber.decode() is not None
    transcriber.push(chunk(2.0))
    final = transcriber.finish()
    assert final.text == "word"
    assert final.is_final is True


def test_finish_on_an_empty_stream_is_harmless():
    transcriber, _prompts = make([])
    partial = transcriber.finish()
    assert isinstance(partial, Partial)
    assert partial.text == ""
    assert partial.is_final is True


def test_audio_is_held_back_so_the_last_decode_is_not_a_fragment():
    """The carry: one second stays undecoded, and the finish still publishes it."""
    seen: list[float] = []
    answers = ["first", "second"]

    def transcribe(window, _prompt):
        seen.append(len(window) / RATE)
        return answers.pop(0), 0.5

    transcriber = StreamingTranscriber(
        StreamingConfig(model="unused", chunk_seconds=2.0, carry_seconds=1.0, transcribe=transcribe)
    )
    transcriber.push(chunk(3.0))
    assert transcriber.ready() is True
    transcriber.decode()
    assert seen == [2.0]  # the second of audio stayed in the buffer
    assert transcriber.finish().text == "first second"


def test_a_long_chunk_is_decoded_before_it_reaches_the_cap():
    """`max_chunk_seconds` keeps a buffer from growing without bound."""
    transcriber, _prompts = make(["a", "b"], chunk_seconds=2.0)
    transcriber.config.max_chunk_seconds = 2.5
    transcriber.push(chunk(2.6))
    assert transcriber.ready() is True


def test_a_decode_loop_is_collapsed_to_one_word():
    """The measured failure: a chunk cut mid-sentence makes the model repeat a word."""
    from drishti.audio.streaming_asr import collapse_loops

    text, runs = collapse_loops("మీరు మి మీ మీ మీ మీ మీ స్వంతం")
    assert text == "మీరు మి మీ స్వంతం"
    assert runs == 1


def test_ordinary_repetition_survives():
    """A word said twice, or three times, is speech and stays."""
    from drishti.audio.streaming_asr import collapse_loops

    text, runs = collapse_loops("చాలా చాలా బాగుంది")
    assert text == "చాలా చాలా బాగుంది"
    assert runs == 0
