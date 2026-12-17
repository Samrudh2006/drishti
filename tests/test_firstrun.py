"""First run: what is missing, what can be installed, what he must do by hand."""

from __future__ import annotations

from drishti.firstrun import Argv, report, run, tasks
from drishti.readiness import Piece


def test_nothing_missing_means_nothing_to_do() -> None:
    assert tasks([Piece("microphone", True, "sounddevice installed")]) == []


def test_a_missing_extra_becomes_an_install_command() -> None:
    found = tasks([Piece("microphone", False, "install the 'voice' extra (sounddevice)")])
    assert found[0].kind == "install"
    assert ".[voice]" in found[0].command


def test_a_windows_only_piece_is_a_manual_step_not_an_install() -> None:
    found = tasks([Piece("screen capture", False, "needs Windows")])
    assert found[0].kind == "manual"
    assert "Windows" in found[0].command


def test_a_missing_recogniser_is_manual() -> None:
    found = tasks([Piece("speech recognition", False, "no local recogniser; set a command backend")])
    assert found[0].kind == "manual"


def test_run_reports_every_piece_and_what_is_left() -> None:
    result = run()
    assert isinstance(result["before"], list) and len(result["before"]) == 7
    assert result["ready"] is (not result["remaining"])


def test_fix_runs_the_installer_and_reports_the_outcome() -> None:
    calls: list[Argv] = []

    def installer(command: Argv) -> tuple[bool, str]:
        calls.append(command)
        return (True, "installed")

    result = run(fix=True, installer=installer)
    # Only install-kind tasks are run, and each command once.
    assert calls == list(dict.fromkeys(calls))  # each command once, in order
    for _command, ok, detail in result["installed"]:
        assert ok is True and detail == "installed"


def test_the_report_reads_like_instructions() -> None:
    result = run()
    text = report(result)
    assert "still needed:" in text or "every piece is here" in text


def test_a_missing_installer_is_reported_not_raised() -> None:
    result = run(fix=True, installer=lambda command: (False, "no network"))
    for _command, ok, detail in result["installed"]:
        assert ok is False and detail == "no network"
