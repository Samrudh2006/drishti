"""The three states a person can meet while the Telugu model is not there.

Each test asserts the exact sentence, because the sentence is the feature: a first
Telugu utterance that hangs silently, or that reports a failure without saying what
to do, is the failure this module exists to prevent.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from drishti.voice import swanada


def _write_all(language: str, home: Path, *, content: bytes = b"x") -> None:
    for item in swanada.WEIGHTS[language].files:
        target = home / item.name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content * 0 if item.size else b"")


@pytest.fixture()
def model_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DRISHTI_MODELS_DIR", str(tmp_path))
    return tmp_path


def _fake_stream(payload: bytes) -> "callable":
    def stream(remote: str) -> Iterator[bytes]:
        yield payload

    return stream


def test_a_machine_without_the_model_and_with_a_network_downloads_and_says_when_it_is_ready(
    model_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The start line names the size; the ready line closes it."""
    assert "186 MB" in swanada.start_line("te")
    assert swanada.start_line("te") == "Telugu speech needs a one-time 186 MB model. Downloading it now."
    assert swanada.ready_line("te") == "Telugu speech is ready."

    # The middle line only exists for a slow download, and it says one thing.
    assert swanada.halfway_line("te") == "Still downloading, 50 percent."
    # The figure is the caller's, not a constant in the sentence.
    assert swanada.halfway_line("te", 63) == "Still downloading, 63 percent."
    assert swanada.halfway_line("te", 140) == "Still downloading, 100 percent."


def test_a_machine_without_the_model_and_without_a_network_says_what_still_works(
    model_root: Path,
) -> None:
    with pytest.raises(swanada.SwanadaUnavailable) as caught:
        swanada.ensure("te", online=False)
    sentence = str(caught.value)
    assert sentence == (
        "Telugu speech needs a one-time 186 MB model and there is no connection to fetch it. "
        "I can still hear English. Telugu needs that model."
    ), sentence
    # Telugu keeps the good tier out of reach, so it does not claim the Indic model works.
    assert "weaker model" not in sentence


def test_a_hindi_speaker_is_told_the_truth_about_the_weaker_model(model_root: Path) -> None:
    """"I can still hear English" would be false for Hindi: it falls to whisper-small."""
    with pytest.raises(swanada.SwanadaUnavailable) as caught:
        swanada.ensure("hi", online=False)
    assert str(caught.value).endswith(
        "Hindi will still work, but through the weaker model, so I may mishear."
    ), str(caught.value)


def test_a_download_that_dies_partway_keeps_nothing_and_says_what_to_do(
    model_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A half-written file must not survive, or the next attempt looks installed."""
    home = swanada.folder("te")

    def dies(remote: str) -> Iterator[bytes]:
        raise OSError("connection reset")

    with pytest.raises(swanada.SwanadaUnavailable) as caught:
        swanada.ensure("te", online=True, stream=dies)
    sentence = str(caught.value)
    assert sentence.startswith("The Telugu model download stopped at")
    assert "half-written file is deleted" in sentence
    assert "Say it again and I will retry." in sentence
    assert sentence.endswith("I can still hear English. Telugu needs that model.")
    parts = list(home.glob("*.part")) if home.exists() else []
    assert parts == [], f"a partial download was left behind: {parts}"


def test_a_file_whose_hash_does_not_match_is_not_kept(
    model_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wrong bytes never reach the name the loader opens."""
    home = swanada.folder("te")
    with pytest.raises(swanada.SwanadaUnavailable):
        swanada.ensure("te", online=True, stream=_fake_stream(b"not the model"))
    assert not (home / "swanada_te_ctc_int8.onnx").exists()
    assert list(home.glob("*.part")) == []


def test_every_pinned_hash_is_a_sha256_and_every_size_is_positive() -> None:
    """A git blob id is a SHA-1: pinning one would never match, so this is a guard."""
    for language, weights in swanada.WEIGHTS.items():
        for item in weights.files:
            assert len(item.sha256) == 64, (language, item.name, item.sha256)
            assert all(c in "0123456789abcdef" for c in item.sha256), (language, item.name)
            assert item.size > 0, (language, item.name)


def test_the_pinned_size_is_the_one_the_sentence_quotes() -> None:
    """186 MB is the hash-pinned size, not a rounded guess."""
    model = next(f for f in swanada.WEIGHTS["te"].files if f.name.endswith(".onnx"))
    assert model.size == swanada.ONE_LANGUAGE_BYTES == 185_992_342
    assert swanada.ONE_LANGUAGE_BYTES // 1_000_000 == 185  # 186 MB to one decimal, never 200


def test_the_percent_a_person_hears_is_where_it_actually_stopped(model_root: Path) -> None:
    """It said 0 percent whatever had happened, which is a sentence that is not true."""
    total = swanada.WEIGHTS["te"].files[0].size

    def dies(remote: str) -> Iterator[bytes]:
        yield b"x" * (total // 4)
        raise OSError("connection reset")

    with pytest.raises(swanada.SwanadaUnavailable) as caught:
        swanada.ensure("te", online=True, stream=dies)
    assert "stopped at 24 percent" in str(caught.value), str(caught.value)


def test_a_complete_file_with_the_wrong_hash_is_not_called_a_dropped_download(model_root: Path) -> None:
    """The whole file arrived and was wrong: a different thing from a connection dying."""
    total = swanada.WEIGHTS["te"].files[0].size

    def wrong(remote: str) -> Iterator[bytes]:
        yield b"y" * total

    with pytest.raises(swanada.SwanadaUnavailable) as caught:
        swanada.ensure("te", online=True, stream=wrong)
    sentence = str(caught.value)
    assert sentence.startswith("A file of the Telugu model downloaded but did not match its checksum")
    assert "stopped" not in sentence
    assert list(swanada.folder("te").glob("*.part")) == []


def test_a_build_that_cannot_download_does_not_blame_the_connection(model_root: Path) -> None:
    """Online with no fetcher is not the same state as offline, and must not say it is."""
    with pytest.raises(swanada.SwanadaUnavailable) as caught:
        swanada.ensure("te", online=True, stream=None)
    sentence = str(caught.value)
    assert "cannot download it" in sentence
    assert "no connection" not in sentence
