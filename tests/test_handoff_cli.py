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


def test_a_handoff_shows_the_task_and_what_already_ran(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """What is waiting is stored data; the drift line is the only live read.

    On Windows `cmd_handoff` reads the window list to say what changed, and a runner
    with no interactive desktop never answers that read: this test sat in it until a
    thirty-minute step timeout ended the whole lane, twice. The stored part is what the
    test is about, so the desktop read is stubbed to a reading of the same screen - the
    assertion below then holds on every platform, and the lane stops hanging.
    """
    monkeypatch.setattr(
        "drishti.engine.handoff.WindowsDesk",
        lambda *a, **k: type("Desk", (), {"screen": lambda self: Screen(at=2.0, front="report.docx - Word", windows=("report.docx - Word",))})(),
    )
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


def test_a_desktop_that_never_answers_does_not_hold_the_command(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The product's half of the same fault: a read that never returns must not hang.

    The test above stops the lane depending on a live desktop. This one holds the
    product to a bound for the person who runs `drishti handoff` on a machine whose
    window list has stopped answering: it says it could not read them, and it still
    prints the checkpoint, instead of waiting for a thirty-minute timeout.
    """
    import threading as _threading
    import time as _time

    class Stuck:
        def screen(self) -> Screen:
            _time.sleep(30.0)
            return Screen()

    monkeypatch.setattr("drishti.engine.handoff.WindowsDesk", lambda *a, **k: Stuck())
    monkeypatch.setattr(cli, "HANDOFF_SCREEN_TIMEOUT_S", 0.2)
    monkeypatch.setattr(cli.sys, "platform", "win32")
    store = Store(tmp_path / "handoff.json")
    store.save(Checkpoint(task="rename the report", at=1.0, steps=(Step("open report.docx", "open", sent=True, verified=True),)))
    started = _time.monotonic()
    assert cli.main(["handoff", "--runs-dir", str(tmp_path)]) == 0
    assert _time.monotonic() - started < 5.0
    out = capsys.readouterr().out
    assert "rename the report" in out
    assert "could not be read within" in out
    assert _threading.active_count() >= 1
