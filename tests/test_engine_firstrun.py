"""What the first run tells a person, per platform, before anything is installed.

`drishti first-run` is the first thing anyone sees on a new machine, so its
answer has to be true on the machine it runs on: a piece that needs Windows must
say so rather than look like a broken install, a missing extra must name the
extra, and `--fix` must never run an install command that cannot work there.
"""

from __future__ import annotations

import sys
from typing import Any

import pytest

from drishti import firstrun, readiness


def fake_machine(monkeypatch: pytest.MonkeyPatch, *, platform: str, present: set[str], whisper: bool = False) -> None:
    """A machine with these packages installed, that platform, and maybe whisper."""
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(readiness, "_has", lambda module: module in present)
    monkeypatch.setattr(readiness.shutil, "which", lambda name: "/usr/local/bin/whisper" if whisper else None)


def by_name(pieces: list[Any]) -> dict[str, Any]:
    return {piece.name: piece for piece in pieces}


EVERYTHING = {"sounddevice", "faster_whisper", "uiautomation"}


def test_windows_with_everything_installed_reports_every_piece_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_machine(monkeypatch, platform="win32", present=EVERYTHING)
    pieces = readiness.pieces()
    assert len(pieces) == 7
    assert [piece.name for piece in pieces] == [
        "keyboard hold",
        "microphone",
        "speech recognition",
        "listening pill",
        "element tree",
        "screen capture",
        "element actions",
    ]
    assert readiness.ready() is True
    assert firstrun.tasks(pieces) == [], "nothing to do on a machine that has everything"


def test_windows_without_the_extras_names_the_extra_and_nothing_else_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_machine(monkeypatch, platform="win32", present={"faster_whisper"})
    pieces = by_name(readiness.pieces())
    assert pieces["microphone"].ok is False
    assert "voice" in pieces["microphone"].detail
    assert pieces["element tree"].ok is False
    assert "uia" in pieces["element tree"].detail
    for name in ("keyboard hold", "speech recognition", "listening pill", "screen capture"):
        assert pieces[name].ok is True, f"{name} must not be reported missing on Windows"


def test_windows_without_any_extras_offers_to_install_both(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_machine(monkeypatch, platform="win32", present=set(), whisper=False)
    tasks = firstrun.tasks()
    commands = {task.name: (task.kind, task.command) for task in tasks}
    assert commands["microphone"][0] == "install" and "voice" in commands["microphone"][1]
    assert commands["element tree"][0] == "install" and "uia" in commands["element tree"][1]
    assert commands["speech recognition"][0] == "manual", "a recogniser is not something we install for them"


def test_a_machine_that_is_not_windows_says_so_rather_than_looking_broken(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_machine(monkeypatch, platform="linux", present=EVERYTHING)
    pieces = by_name(readiness.pieces())
    for name in ("keyboard hold", "listening pill", "screen capture", "element tree"):
        assert pieces[name].ok is False, name
        # A missing piece names what it needs on the machine it is on. On Linux that is
        # no longer always Windows: the hotkey and the pill are X11 code the client does
        # not open the talk loop with yet, the element tree needs AT-SPI, and capture
        # needs a display. What must not happen is a piece that looks broken and says
        # nothing a person can act on.
        detail = pieces[name].detail
        assert any(
            word in detail for word in ("Windows", "X11", "AT-SPI", "at-spi", "DISPLAY", "gdbus", "apt")
        ), f"{name} must name what it needs, said {detail!r}"


def test_a_machine_that_is_not_windows_never_offers_a_windows_only_install(monkeypatch: pytest.MonkeyPatch) -> None:
    """UIAutomation is a Windows API; pip cannot make it work elsewhere."""
    fake_machine(monkeypatch, platform="linux", present=set())
    tasks = {task.name: task for task in firstrun.tasks()}
    assert tasks["element tree"].kind == "manual"
    # The manual route on Linux is the accessibility bus, not a pip install of a
    # Windows-only package - which the loop below also checks for every task.
    command = tasks["element tree"].command.lower()
    assert "at-spi" in command or "gdbus" in command, tasks["element tree"].command
    for task in tasks.values():
        assert "uia" not in task.command.lower(), f"{task.name} would try to install a Windows-only package"


def test_fix_runs_no_install_command_on_a_platform_that_cannot_use_it(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_machine(monkeypatch, platform="linux", present=set())
    ran: list[firstrun.Argv] = []

    def installer(command: firstrun.Argv) -> tuple[bool, str]:
        ran.append(command)
        return (True, "installed")

    result = firstrun.run(fix=True, installer=installer)
    assert all(".[uia]" not in command for command in ran), f"ran {ran}"
    assert [entry[0] for entry in result["installed"]] == [
        task.command for task in firstrun.tasks() if task.argv in ran
    ], "each command ran once, and the result says so"


def test_a_whisper_command_on_path_counts_as_speech_recognition(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_machine(monkeypatch, platform="win32", present={"sounddevice", "uiautomation"}, whisper=True)
    piece = by_name(readiness.pieces())["speech recognition"]
    assert piece.ok is True
    assert "faster-whisper" in piece.detail, "it says which recogniser it found"


def test_without_any_recogniser_speech_recognition_says_what_to_do(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_machine(monkeypatch, platform="win32", present=EVERYTHING - {"faster_whisper"}, whisper=False)
    piece = by_name(readiness.pieces())["speech recognition"]
    assert piece.ok is False
    assert "faster-whisper" in piece.detail


def test_fix_installs_each_command_once_and_rechecks(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_machine(monkeypatch, platform="win32", present=set())
    ran: list[firstrun.Argv] = []

    def installer(command: firstrun.Argv) -> tuple[bool, str]:
        ran.append(command)
        return (True, "installed")

    result = firstrun.run(fix=True, installer=installer)
    assert len(ran) == len(set(ran)), "the same command is not run twice"
    assert result["before"] and result["after"], "both sides of the install are reported"
    assert result["installed"] and result["remaining"] is not None


def test_without_fix_nothing_is_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_machine(monkeypatch, platform="win32", present=set())
    ran: list[firstrun.Argv] = []

    def installer(command: firstrun.Argv) -> tuple[bool, str]:
        ran.append(command)
        return (True, "installed")

    result = firstrun.run(fix=False, installer=installer)
    assert ran == []
    assert result["installed"] == []
    assert result["ready"] is False


def test_the_report_reads_as_a_list_of_what_is_left(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_machine(monkeypatch, platform="win32", present={"faster_whisper"})
    text = firstrun.report(firstrun.run(fix=False))
    assert "MISS microphone" in text
    assert "still needed:" in text
    assert "drishti live --listen" not in text, "it does not promise the loop when pieces are missing"


def test_the_report_says_so_when_every_piece_is_here(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_machine(monkeypatch, platform="win32", present=EVERYTHING)
    text = firstrun.report(firstrun.run(fix=False))
    assert "every piece is here" in text
    assert "drishti live --listen" in text


def test_the_installer_runs_only_its_own_argument_vectors(monkeypatch: pytest.MonkeyPatch) -> None:
    """`--fix` runs an executable argument vector, and only one of its own.

    The vectors are built here, not pasted together, and the runner refuses anything
    that is not one of them: a string, a vector from somewhere else, or a vector with
    one more element in it. That refusal is what makes "fixed argument vectors" a
    property of the code rather than a hope about its callers.
    """
    from types import SimpleNamespace

    ran: list[Any] = []

    def run(*args: Any, **kwargs: Any) -> Any:
        ran.append((args, kwargs))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(firstrun.subprocess, "run", run)
    for argv in (
        (sys.executable, "-m", "pip", "install", "requests"),
        (sys.executable, "-m", "pip", "install", "-e", ".[voice]", "--index-url", "https://example.invalid"),
        "pip install requests",
    ):
        ok, why = firstrun.default_installer(argv)  # type: ignore[arg-type]
        assert ok is False and "argument vector" in why, (argv, ok, why)
    assert ran == [], ran
    ok, _ = firstrun.default_installer(firstrun._pip_argv("voice"))
    assert ok is True and len(ran) == 1
    assert ran[0][1].get("shell") is False, "the installer must not ask a shell to read the vector"
