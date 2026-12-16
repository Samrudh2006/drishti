"""`drishti status` says which layer serves each piece, from the code itself."""

from __future__ import annotations

import pytest

from drishti.engine.select import report


def test_nothing_is_ours_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DRISHTI_ENGINE", raising=False)
    monkeypatch.delenv("DRISHTI_PROVIDERS", raising=False)
    said = report()
    assert said["engine"] == said["sink"] == said["gate"] == said["task store"] == "vendored"
    assert said["providers"] == "vendored"


def test_the_switch_turns_every_piece_over(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRISHTI_ENGINE", "ours")
    monkeypatch.delenv("DRISHTI_PROVIDERS", raising=False)
    said = report()
    assert said["engine"] == said["sink"] == said["gate"] == said["task store"] == "ours"
    assert said["providers"] == "vendored", "the provider layer has its own switch"


def test_the_provider_layer_has_its_own_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRISHTI_PROVIDERS", "ours")
    assert report()["providers"] == "ours"


def test_an_explicit_choice_beats_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRISHTI_ENGINE", "ours")
    assert report("vendored")["engine"] == "vendored"


def test_the_command_prints_what_it_says(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from drishti.cli import main

    monkeypatch.setenv("DRISHTI_ENGINE", "ours")
    assert main(["status"]) == 0
    printed = capsys.readouterr().out
    assert "engine: ours" in printed
    assert "provider vendors we serve:" in printed
