"""The Telugu model arrives in the background, announced once, and never blocks.

Each test here is one of the sentences a person meets, plus the two rules that make
them honest: the ready line only after the hash matched, and a failure that is said
once rather than on every utterance.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Iterator

import pytest

from drishti.voice import swanada
from drishti.voice.models import DOWNLOADING, FAILED, READY, Downloads


@pytest.fixture()
def model_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(swanada, "models_root", lambda: tmp_path)
    return tmp_path


@pytest.fixture()
def one_small_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[str, bytes]:
    """One language whose model is a few bytes, so the hash path runs for real."""
    payload = b"model-bytes"
    import hashlib

    digest = hashlib.sha256(payload).hexdigest()
    weights = swanada.Weights("te", (swanada.File("x/model.bin", "model.bin", len(payload), digest),))
    monkeypatch.setitem(swanada.WEIGHTS, "te", weights)
    monkeypatch.setattr(swanada, "models_root", lambda: tmp_path)
    return "te", payload


# How long the stand-in download is held open. A request that waited for it waits this
# long, so the bound in the test below is a fraction of it rather than a number that held
# on one machine.
GATE_WAIT_S = 2.0


def stream_of(payload: bytes, gate: threading.Event | None = None) -> object:
    def stream(remote: str) -> Iterator[bytes]:
        if gate is not None:
            gate.wait(GATE_WAIT_S)
        yield payload

    return stream


def test_the_first_utterance_announces_the_download_and_does_not_block(one_small_file: tuple[str, bytes]) -> None:
    language, payload = one_small_file
    said: list[str] = []
    gate = threading.Event()
    downloads = Downloads(say=said.append, stream=stream_of(payload, gate))
    started = time.monotonic()
    state = downloads.request(language)
    took = time.monotonic() - started
    assert state == DOWNLOADING
    assert took < GATE_WAIT_S / 2, f"request blocked for {took:.2f}s on the audio path"
    assert said == [swanada.start_line(language)]
    gate.set()
    downloads.wait(2.0)
    assert downloads.status(language) == READY


def test_a_second_utterance_while_downloading_says_nothing_more(one_small_file: tuple[str, bytes]) -> None:
    language, payload = one_small_file
    said: list[str] = []
    gate = threading.Event()
    downloads = Downloads(say=said.append, stream=stream_of(payload, gate))
    downloads.request(language)
    downloads.request(language)
    downloads.request(language)
    assert said == [swanada.start_line(language)], said
    gate.set()
    downloads.wait(2.0)


def test_the_ready_line_is_said_once_and_only_after_the_hash_matched(
    one_small_file: tuple[str, bytes],
) -> None:
    language, payload = one_small_file
    said: list[str] = []
    downloads = Downloads(say=said.append, stream=stream_of(payload))
    downloads.request(language)
    downloads.wait(2.0)
    assert said == [swanada.start_line(language), swanada.ready_line(language)]
    assert downloads.ready(language) is True
    downloads.request(language)
    assert len(said) == 2, said


def test_a_wrong_file_never_says_ready(one_small_file: tuple[str, bytes]) -> None:
    language, _payload = one_small_file
    said: list[str] = []
    downloads = Downloads(say=said.append, stream=stream_of(b"not the model"))
    downloads.request(language)
    downloads.wait(2.0)
    assert downloads.status(language) == FAILED
    assert swanada.ready_line(language) not in said
    assert said[0] == swanada.start_line(language)
    assert "did not match its checksum" in said[-1], said


def test_a_failure_is_said_once_and_not_retried_on_every_utterance(
    one_small_file: tuple[str, bytes],
) -> None:
    language, _payload = one_small_file
    said: list[str] = []
    downloads = Downloads(say=said.append, stream=stream_of(b"wrong"))
    downloads.request(language)
    downloads.wait(2.0)
    after_first = list(said)
    for _ in range(5):
        downloads.request(language)
    assert said == after_first, said
    # An explicit ask is the one thing that tries again.
    assert downloads.request(language, again=True) == DOWNLOADING
    downloads.wait(2.0)


def test_a_build_with_no_fetcher_says_the_true_sentence_once(one_small_file: tuple[str, bytes]) -> None:
    language, _payload = one_small_file
    said: list[str] = []
    downloads = Downloads(say=said.append, stream=None)
    assert downloads.request(language) == FAILED
    downloads.request(language)
    assert said == [swanada.unwired_line(language)], said


def test_two_languages_are_announced_separately(one_small_file: tuple[str, bytes], monkeypatch: pytest.MonkeyPatch) -> None:
    language, payload = one_small_file
    import hashlib

    monkeypatch.setitem(
        swanada.WEIGHTS,
        "hi",
        swanada.Weights("hi", (swanada.File("x/hi.bin", "hi.bin", len(payload), hashlib.sha256(payload).hexdigest()),)),
    )
    said: list[str] = []
    downloads = Downloads(say=said.append, stream=stream_of(payload))
    downloads.request("te")
    downloads.request("hi")
    downloads.wait(2.0)
    assert swanada.start_line("te") in said and swanada.start_line("hi") in said, said


def test_the_router_uses_the_better_tier_only_when_the_model_is_there(
    one_small_file: tuple[str, bytes],
) -> None:
    from drishti.voice.chain import Router

    language, payload = one_small_file
    calls: list[str] = []

    def swanada_tier(pcm: bytes, rate: int, lang: str) -> str:
        calls.append("swanada")
        return "తెలుగు"

    def whisper_tier(pcm: bytes, rate: int, lang: str) -> str:
        calls.append("whisper")
        return "తెలుగు"

    gate = threading.Event()
    downloads = Downloads(say=lambda line: None, stream=stream_of(payload, gate))
    router = Router(
        {"swanada": swanada_tier, "whisper": whisper_tier},
        detector=lambda pcm, rate: (language, 0.9),
        downloads=downloads,
    )
    router.transcribe(b"\x00\x00" * 8000)
    assert calls == ["whisper"], "the absent model's tier was used anyway"
    gate.set()
    downloads.wait(2.0)
    router.transcribe(b"\x00\x00" * 8000)
    assert calls[-1] == "swanada", calls


def test_status_does_not_stat_the_disk_on_every_utterance(one_small_file: tuple[str, bytes], monkeypatch: pytest.MonkeyPatch) -> None:
    """The router asks on every utterance; five stats a turn is not free on a slow disk."""
    language, payload = one_small_file
    calls = {"n": 0}
    real = swanada.installed

    def counted(lang: str) -> bool:
        calls["n"] += 1
        return real(lang)

    monkeypatch.setattr(swanada, "installed", counted)
    downloads = Downloads(say=lambda line: None, stream=stream_of(payload))
    for _ in range(10):
        assert downloads.status(language) == "absent"
    assert calls["n"] == 1, f"the disk was asked {calls['n']} times in ten utterances"

    downloads.request(language)
    downloads.wait(2.0)
    before = calls["n"]
    for _ in range(10):
        assert downloads.status(language) == READY
    assert calls["n"] == before, "a ready model was looked for again on disk"
