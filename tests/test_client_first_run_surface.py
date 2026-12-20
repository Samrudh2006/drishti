"""The three sentences a person meets on their first run, and what they must say.

Measured on 20 December 2026 by running the documented sequence on a clean clone:

* the first-run page - the hotkey, the model state, the box for a first task - never
  opened, because `_is_installed()` was `sys.frozen` alone and a source install is never
  frozen;
* the brain printed `start Drishti with: drishti-client ...`, a command a source install
  does not provide;
* a dry-run task answered with "the brain asked to look at the screen and this run has no
  panel to ask in", and nothing about the task.

Each test here fails on the code before that date, and the failure names the sentence a
person would have read instead.
"""

from __future__ import annotations

import argparse
import importlib.util
import shutil

from drishti.cli import _client_command
from drishti.client.__main__ import _consent_answer, _is_installed


def _args(mode: str) -> argparse.Namespace:
    return argparse.Namespace(mode=mode)


def test_a_source_install_is_a_persons_install() -> None:
    """`pip install -e .` is how the documented route begins, so it must open the page."""
    assert _is_installed(frozen=False, under_pytest=False) is True


def test_a_test_run_does_not_open_the_page() -> None:
    assert _is_installed(frozen=False, under_pytest=True) is False


def test_a_frozen_build_always_counts() -> None:
    assert _is_installed(frozen=True, under_pytest=True) is True


def test_the_brain_prints_a_command_this_install_has() -> None:
    """The one line on a person's screen must name something that runs here."""
    command = _client_command()
    if command.startswith("python -m drishti.client"):
        assert importlib.util.find_spec("drishti.client.__main__") is not None
    else:
        assert shutil.which(command) is not None, f"the brain tells a person to run {command!r}, which is not on PATH"


def test_dry_run_answers_the_screen_question_instead_of_complaining(capsys: object) -> None:
    """Nothing is carried out in dry run, so there is nothing to ask a panel about."""
    assert _consent_answer(_args("dry-run"), None, lambda: False) is True
    printed = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "dry run" in printed
    assert "no panel to ask in" not in printed


def test_drive_mode_still_asks() -> None:
    """The question is real when something will be carried out."""
    assert _consent_answer(_args("drive"), None, lambda: False) is False
