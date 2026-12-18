"""The `drishti handoff` command: what is waiting, and what changed since.

Read-only unless `--clear`. The rule that decides what resuming means is in
`tests/test_handoff.py`; this is the command that shows the person what is waiting.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drishti import cli
from drishti.engine.handoff import Checkpoint, Screen, Step, Store


def test_a_handoff_with_nothing_waiting_says_so(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["handoff", "--runs-dir", str(tmp_path)]) == 1
    assert "nothing is waiting" in capsys.readouterr().out


def test_a_handoff_shows_the_task_and_what_already_ran(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = Store(tmp_path / "handoff.json")
    store.save(
        Checkpoint(
            task="rename the report",
            at=1.0,
            reason="interrupted (user input)",
            steps=(Step("open report.docx", "open", sent=True, verified=True), Step("press #2", "press", sent=True)),
            screen=Screen(at=1.0, front="report.docx - Word", windows=("report.docx - Word",)),
        )
    )
    assert cli.main(["handoff", "--runs-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "rename the report" in out
    assert "done: open report.docx" in out
    assert "sent, not confirmed: press #2" in out
    assert 'say "continue"' in out


def test_clearing_a_handoff_forgets_it(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    Store(tmp_path / "handoff.json").save(Checkpoint(task="rename the report"))
    assert cli.main(["handoff", "--runs-dir", str(tmp_path), "--clear"]) == 0
    assert not Store(tmp_path / "handoff.json").exists()
