"""The command line is Drishti's, and it does real work."""

from __future__ import annotations

from pathlib import Path
from typing import Any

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


def test_config_dir_is_drishti() -> None:
    assert config_dir().name == "drishti"


def test_version_string() -> None:
    assert __version__.count(".") == 2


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
