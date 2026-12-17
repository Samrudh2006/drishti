"""The command line is Drishti's, and it does real work."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from drishti import APP_NAME, __version__
from drishti.cli import build_parser, main
from drishti.config import config_dir


def test_parser_is_named_drishti() -> None:
    parser = build_parser()
    assert parser.prog == "drishti"
    assert APP_NAME == "Drishti"


def test_make_writes_a_real_file(tmp_path: Path) -> None:
    code = main(["make", "make a presentation about Telugu speech models", "--out", str(tmp_path)])
    assert code == 0
    files = list(tmp_path.glob("*.pptx"))
    assert len(files) == 1
    assert files[0].stat().st_size > 5000


def test_do_runs_several_tasks_and_builds_each_file(tmp_path: Path) -> None:
    code = main(
        [
            "do",
            "make a poster about the demo, then write a report about the launch",
            "--out",
            str(tmp_path),
        ]
    )
    assert code == 0
    kinds = sorted(path.suffix for path in tmp_path.iterdir())
    assert kinds == [".docx", ".png"]


def test_free_models_command_prints_ids(capsys) -> None:
    assert main(["free-models"]) == 0
    out = capsys.readouterr().out
    assert ":free" in out
    assert "on_rate_limit" in out


def test_config_dir_is_drishti(monkeypatch: pytest.MonkeyPatch) -> None:
    """With no override, the folder is called drishti.

    The suite points DRISHTI_HOME at a folder of its own so no test writes into the
    person's real one, and `config_dir()` correctly follows that override. What this
    test means is the default name, so it asks for the default: the override is removed
    for the length of the test. Asserting the literal name with the override in place
    tested the harness, not the product.
    """
    monkeypatch.delenv("DRISHTI_HOME", raising=False)
    monkeypatch.delenv("DRISHTI_DATA_DIR", raising=False)
    assert config_dir().name == "drishti"


def test_version_string() -> None:
    assert __version__.count(".") == 2


def test_a_screen_goal_says_what_actually_runs_it() -> None:
    """`drishti do` has no screen runner, and the old code blamed a missing engine.

    It imported `run_task` from `vendored.tasks.routines`, a name that module never
    had, so every screen goal said the engine was not reachable in the install while
    the engine was there. The report has to be true: what this command cannot do, and
    the two things that can.
    """
    from drishti.cli import _screen_runner

    said = _screen_runner("open chrome")
    assert said["ok"] is False
    assert said["reason"] == "no screen runner in this command"
    assert 'drishti run --text "open chrome"' in said["summary"]
    assert "drishti serve" in said["summary"]
    assert "not reachable" not in said["summary"]


def test_a_character_the_console_cannot_encode_does_not_kill_the_command(monkeypatch: Any) -> None:
    """A window name with U+200E in it killed `drishti elements` on cp1252.

    The crash is in the console, not in the tree: the tree had been read and the
    print died. A stream that cannot encode a name must lose the character, not the
    command - and it has to hold in his own terminal, not only in CI.
    """
    import io
    import sys

    from drishti import cli

    narrow = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", narrow)
    monkeypatch.setattr(sys, "stderr", narrow)
    cli.safe_console()
    print("Add a site \u200e dialog")  # would raise UnicodeEncodeError before
    narrow.flush()
