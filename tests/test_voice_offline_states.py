"""The two failure states the todo asks for, with the exact sentence a person meets.

Absent with no network, and a download that dies partway. Both are sentences rather
than descriptions, and the offline one has to say what still works - English - and
not only what does not.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Iterator

import pytest

from drishti.voice import swanada
from drishti.voice.models import Downloads


@pytest.fixture()
def one_small_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[str, bytes]:
    payload = b"model-bytes"
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setitem(swanada.WEIGHTS, "te", swanada.Weights("te", (swanada.File("x/model.bin", "model.bin", len(payload), digest),)))
    monkeypatch.setattr(swanada, "models_root", lambda: tmp_path)
    return "te", payload


def test_the_offline_sentence_says_what_still_works() -> None:
    """Telugu says English still works; Hindi says Hindi still works, weaker."""
    for sentence in (swanada.absent_line("te"), swanada.unwired_line("te")):
        assert "186 MB" in sentence, sentence
        assert "I can still hear English" in sentence, sentence
    for sentence in (swanada.absent_line("hi"), swanada.unwired_line("hi")):
        assert "still work" in sentence, sentence
        assert "weaker model" in sentence, sentence


def test_a_download_that_dies_partway_says_where_and_leaves_nothing_behind(
    one_small_file: tuple[str, bytes],
) -> None:
    language, payload = one_small_file
    said: list[str] = []

    def dies(remote: str) -> Iterator[bytes]:
        yield payload[:4]
        raise OSError("connection reset")

    downloads = Downloads(say=said.append, stream=dies)
    downloads.request(language)
    downloads.wait(2.0)

    # The start line first, then where it stopped: 4 of the 11 bytes arrived.
    assert said[0] == swanada.start_line(language), said
    assert said[-1] == swanada.stopped_line(language, 36), said
    assert "half-written file is deleted" in said[-1], said[-1]
    folder = swanada.folder(language)
    assert not (folder / "model.bin").exists(), "a half-written model was left where it could be used"
    assert list(folder.glob("*.part")) == [], list(folder.glob("*.part"))
