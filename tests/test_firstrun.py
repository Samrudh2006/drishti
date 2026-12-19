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


def test_an_installed_copy_is_told_to_install_the_package_not_the_checkout() -> None:
    """`pip install -e .[voice]` cannot work outside a checkout.

    The tarball's first run printed that command, so a person who had installed the
    artifact was told to run something that could only fail. An installed copy is
    told the package name the extra needs.
    """
    from drishti import firstrun

    original = firstrun._installed
    try:
        firstrun._installed = lambda: True
        found = firstrun.tasks([Piece("microphone", False, "install the 'voice' extra (sounddevice)")])
        assert found[0].kind == "install"
        assert "sounddevice" in found[0].command
        assert "-e" not in found[0].command.split(), found[0].command
    finally:
        firstrun._installed = original


def test_a_checkout_is_still_told_to_install_the_extra_in_place() -> None:
    from drishti import firstrun

    original = firstrun._installed
    try:
        firstrun._installed = lambda: False
        found = firstrun.tasks([Piece("microphone", False, "install the 'voice' extra (sounddevice)")])
        assert "-e" in found[0].command.split(), found[0].command
        assert ".[voice]" in found[0].command
    finally:
        firstrun._installed = original
