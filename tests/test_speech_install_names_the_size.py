"""The size is named before the first byte moves, on both families of model.

He has said it more than once in his own words: a silent wait reads to him as broken.
`pip takes 2-5 minutes, it is downloading, not hung` is in his install steps for the
same reason. A progress line with no size is the same defect one step along - a number
going up with nothing saying what it is going up to - so the first line of an install
names the size, and it comes before any `progress` line.

Both paths are held here: the Indic tier (`swanada:te`, 186 MB, what Telugu runs on)
and the local_speech catalog (`parakeet:v3` and the whisper sizes).
"""

from __future__ import annotations

import pytest

from drishti import cli
from drishti.audio import local_speech


def run(*argv: str) -> list[str]:
    args = cli.build_parser().parse_args(["speech-model", *argv])
    code = cli.cmd_speech_model(args)
    assert code == 0
    return []


def lines(capsys: pytest.CaptureFixture[str]) -> list[str]:
    return [line for line in capsys.readouterr().out.splitlines() if line.strip()]


def test_the_telugu_install_names_its_size_before_it_starts(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from drishti.voice import swanada

    def fetch(language: str, *, stream: object = None) -> None:
        # The download, without the network: what is under test is the line before it.
        return None

    monkeypatch.setattr(swanada, "fetch", fetch)
    monkeypatch.setattr(swanada, "http_stream", lambda remote: iter(()))
    assert cli.cmd_speech_model(cli.build_parser().parse_args(["speech-model", "install", "swanada:te"])) == 0
    out = lines(capsys)
    assert out, "the install said nothing at all"
    assert "186 MB" in out[0], f"the first line does not name the size: {out[0]!r}"
    assert out[0].startswith("Telugu speech needs a one-time"), out[0]
    assert not any(line.startswith("progress") for line in out[:1]), "a progress line came before the size"
    assert out[-1] == "ready"


def test_a_local_speech_install_names_its_size_first(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(local_speech, "runtime_available", lambda: True)
    monkeypatch.setattr(local_speech, "python_supported", lambda: True)
    monkeypatch.setattr(local_speech, "install", lambda spec, progress: progress(0.5))
    assert cli.cmd_speech_model(cli.build_parser().parse_args(["speech-model", "install", "whisper:small"])) == 0
    out = lines(capsys)
    assert "MB" in out[0], f"the first line does not name the size: {out[0]!r}"
    assert out[1].startswith("progress"), f"the size was not the first line: {out[:2]}"
    assert out[-1] == "ready"


def test_a_build_that_cannot_fetch_never_claims_to_be_downloading(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """No runtime: the sentence, and not one word about downloading anything."""
    monkeypatch.setattr(local_speech, "runtime_available", lambda: False)
    monkeypatch.setattr(local_speech, "python_supported", lambda: True)
    assert cli.cmd_speech_model(cli.build_parser().parse_args(["speech-model", "install", "whisper:small"])) == 1
    out = lines(capsys)
    assert out and out[0].startswith("error "), out
    assert not any("Downloading it now" in line for line in out), out


def test_the_size_sentence_is_summed_from_the_catalog_that_is_hashed() -> None:
    """The number cannot drift from the bytes: both come from the same catalog."""
    total = sum(size for _, size, _ in local_speech.MODELS["whisper:small"].files.values())
    assert local_speech.start_line("whisper:small") == (
        f"whisper:small speech needs a one-time {total // 1_000_000} MB model. Downloading it now."
    )
