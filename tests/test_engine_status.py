"""`drishti status` says which layer serves each piece, from the code itself."""

from __future__ import annotations

import pytest

from drishti.engine.select import report


def test_the_loop_is_the_only_vendored_piece_left(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DRISHTI_ENGINE", raising=False)
    said = report()
    # The default moved on 17 December: the loop that runs a task is ours now too.
    assert said["engine"] == "ours"
    assert said["sink"] == said["gate"] == said["task store"] == "ours"
    # The provider layer has no other implementation left to fall back to.
    assert said["providers"] == "ours"


def test_the_switch_turns_every_piece_over(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRISHTI_ENGINE", "ours")
    said = report()
    assert said["engine"] == said["sink"] == said["gate"] == said["task store"] == "ours"
    assert said["providers"] == "ours"


def test_the_old_provider_switch_no_longer_moves_anything(monkeypatch: pytest.MonkeyPatch) -> None:
    """DRISHTI_PROVIDERS is gone with the vendored adapters; a leftover value is
    ignored rather than quietly selecting something that no longer exists."""
    monkeypatch.setenv("DRISHTI_PROVIDERS", "vendored")
    assert report()["providers"] == "ours"


def test_an_explicit_choice_beats_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """There is one engine, so the choice cannot beat anything: every name reports ours,
    and a name for the retired loop is recorded rather than obeyed."""
    monkeypatch.setenv("DRISHTI_ENGINE", "ours")
    assert report("vendored")["engine"] == "ours"
    assert "retired" in report("vendored")["engine fallback"]


def test_the_command_prints_what_it_says(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from drishti.cli import main

    monkeypatch.setenv("DRISHTI_ENGINE", "ours")
    assert main(["status"]) == 0
    printed = capsys.readouterr().out
    assert "engine: ours" in printed
    assert "provider vendors we serve:" in printed
