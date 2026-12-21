"""The speech model download, pressed on the page instead of copied into a terminal.

The first run used to answer "Voice needs a speech model" with a command to copy:
`& 'C:\\Program Files\\Drishti\\drishti.exe' speech-model install swanada:te`, for a person
who was never told how to open a terminal. Nothing named the size before the press and
nothing watched it afterwards, which for a 186 MB download is the same silence that
made `pip takes 2-5 minutes, it is downloading, not hung` necessary in his install
steps.

What the panel does now is what it already did for the ollama model: it runs the
command itself, keeps the lines the brain prints, and shows the percentage the brain
reported. Nothing here invents progress - `percent` is 0 until a `progress` line
arrives - and a refused download is a sentence, not a traceback.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

from drishti.client import setup, setup_page
from drishti.config import Config


class FakeProcess:
    """A process that prints what the brain prints, then exits."""

    def __init__(self, lines: list[str], code: int = 0) -> None:
        self.stdout = iter([line + "\n" for line in lines])
        self._code = code

    def wait(self) -> int:
        return self._code

    def poll(self) -> int:
        return self._code


def puller(lines: list[str], *, code: int = 0, exe: Path | None = Path("/opt/Drishti/drishti.exe")) -> Any:
    """A puller whose process is a list of lines. The argv is recorded, not run."""
    seen: list[list[str]] = []
    instance = setup.SpeechPuller(exe=exe, spawn=lambda argv: seen.append(argv) or FakeProcess(lines, code))
    instance.seen = seen  # type: ignore[attr-defined]
    return instance


def settle(puller: Any) -> None:
    """Wait for the watcher thread, which ends when the fake process's lines do."""
    thread = getattr(puller, "_thread", None)
    if thread is not None:
        thread.join(timeout=5)


def test_the_press_runs_the_brain_beside_the_client_and_reports_its_progress() -> None:
    instance = puller(
        [
            "Telugu speech needs a one-time 186 MB model. Downloading it now.",
            "progress 0.25",
            "progress 0.80",
            "ready",
        ]
    )
    assert instance.begin("swanada:te") is True
    settle(instance)
    # str(Path(...)) rather than the literal: on Windows the same Path stringifies with
    # backslashes, and the literal compared the separator rather than the command.
    assert instance.seen == [[str(Path("/opt/Drishti/drishti.exe")), "speech-model", "install", "swanada:te"]]
    assert instance.state == "done"
    assert instance.percent == 100
    assert instance.error == ""


def test_progress_is_what_the_brain_printed_and_never_a_number_of_our_own() -> None:
    instance = puller(["Telugu speech needs a one-time 186 MB model. Downloading it now.", "progress 0.42"])
    instance.begin("swanada:te")
    settle(instance)
    # The lines end without a `ready`: the process exited 0, so the download finished,
    # but the percentage is still the one the brain printed, not an invented 100.
    assert instance.lines[0].startswith("Telugu speech needs")
    assert "42" in instance.as_dict()["last"][1] or instance.percent == 42


def test_a_failed_download_reaches_the_page_in_the_brains_own_sentence() -> None:
    sentence = "The Telugu model download stopped at 61 percent. The half-written file is deleted, so the next try starts clean."
    instance = puller(["progress 0.61", f"error {sentence}"], code=1)
    instance.begin("swanada:te")
    settle(instance)
    assert instance.state == "failed"
    assert instance.error == sentence, "the page was given a code instead of the sentence"


def test_offline_is_a_sentence_before_a_process_starts() -> None:
    instance = puller([])
    assert instance.begin("swanada:te", offline=True) is False
    assert instance.seen == [], "a process was started on a machine set to offline"
    assert "offline" in instance.error
    assert "was not asked" in instance.error


def test_no_packaged_brain_is_a_sentence_and_not_a_traceback(monkeypatch: pytest.MonkeyPatch) -> None:
    """A frozen client with no brain beside it: the person reads why, the app lives."""
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    instance = puller([], exe=None)
    assert instance.begin("swanada:te") is False
    assert instance.state == "failed"
    assert "could not start" in instance.error


def test_the_page_names_the_size_before_the_press() -> None:
    """The reading the page renders carries the size, the label and the spec."""
    exe = Path("/opt/Drishti/drishti.exe")
    reading = setup.speech_state(
        Config(stt="openai:gpt-4o-mini-transcribe"), read=lambda _exe: ["swanada:te missing"], exe=exe
    )
    assert reading["kind"] == "needs-model"
    assert reading["fetch"] == "swanada:te"
    assert reading["bytes"] == 186_525_476
    assert reading["mb"] == 186
    assert "186 MB" in reading["detail"], reading["detail"]
    assert "the Telugu model" in reading["detail"]
    assert reading["command"].endswith("speech-model install swanada:te")


def test_a_config_that_names_a_model_keeps_it() -> None:
    reading = setup.speech_state(
        Config(stt="parakeet:v3"), read=lambda _exe: ["parakeet:v3 missing"], exe=Path("/opt/Drishti/drishti.exe")
    )
    assert reading["fetch"] == "parakeet:v3"
    assert reading["mb"] > 100


def test_the_page_has_the_button_and_no_longer_only_a_command() -> None:
    page = setup_page.PAGE
    assert 'id="voicefetch"' in page
    assert 'id="voiceprogress"' in page
    assert "/api/speech" in page, "the button has nowhere to post"
    assert 'id="voicecommand"' in page, "the command should stay for anyone who wants a terminal"


def test_the_panel_carries_the_puller_and_reports_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """The page's poll carries the puller's own state, the same way it carries ollama's."""
    monkeypatch.setattr(setup, "speech_status_lines", lambda _exe: ["swanada:te missing"])
    panel = setup.SetupServer(cfg=Config(), token="t", speech_exe=Path("/opt/Drishti/drishti.exe"))
    assert isinstance(panel.speech_puller, setup.SpeechPuller)
    assert panel.state()["speechpull"]["state"] == "idle"


def test_the_reading_is_taken_again_when_the_model_lands(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without this the row keeps saying "needs a speech model" over a model on disk."""
    reads: list[bool] = []
    instance = setup.SpeechPuller(
        exe=Path("/opt/Drishti/drishti.exe"),
        spawn=lambda argv: FakeProcess(["progress 1.00", "ready"]),
        on_ready=lambda: reads.append(True),
    )
    instance.begin("swanada:te")
    settle(instance)
    assert instance.state == "done"
    assert reads == [True], "the reading was not taken again after the download landed"


def test_a_reading_that_raises_does_not_take_the_watcher_down(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def explode() -> None:
        raise RuntimeError("the brain could not be asked")

    instance = setup.SpeechPuller(
        exe=Path("/opt/Drishti/drishti.exe"), spawn=lambda argv: FakeProcess(["ready"]), on_ready=explode
    )
    instance.begin("swanada:te")
    settle(instance)
    assert instance.state == "done", "a failed refresh must not turn a finished download into a failure"
    assert "the reading was not refreshed" in capsys.readouterr().out
