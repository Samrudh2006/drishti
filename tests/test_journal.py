"""What the agent did, in a file that says when it was edited.

The pill says what is happening while it happens; this is what is left afterwards,
and it has to survive the process, the person, and anyone the person shows it to. One
line per action, append-only, each line carrying the hash of the line before it.

What these tests hold: that a line is written for every action including the ones that
failed; that the before and after of the screen are on it; that an edited line, a
deleted line and a reordered file are each caught at their own line number; that a
second open continues the chain rather than starting a fresh one; and that the loop
writes exactly as many lines as it ran actions.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from drishti.engine.decide import parse
from drishti.engine.gate import Frame
from drishti.engine.journal import GENESIS, Journal, digest, records
from drishti.engine.loop import EngineLoop, Outcome, screen_says


class Frames:
    def __init__(self, frames: list[Frame]) -> None:
        self.frames = frames
        self.index = 0

    def newest(self) -> Frame | None:
        if not self.frames:
            return None
        frame = self.frames[min(self.index, len(self.frames) - 1)]
        self.index += 1
        return frame


def moved(seq: int) -> Frame:
    return Frame(width=1000, height=800, at_ms=seq, seq=seq, meta={"windows": 3, "changed_rect": [0, 0, 900, 700]})


def test_one_line_per_action_with_what_the_screen_said(tmp_path: Path) -> None:
    book = Journal(tmp_path / "journal.jsonl", clock=lambda: 12.0)
    book.record("click 10 20", before="seq=1 windows=3", after="seq=2 windows=4", sent=True, verified=True)
    book.record('type "hi"', before="seq=2 windows=4", after="seq=3 windows=4", sent=True)
    lines = records(tmp_path / "journal.jsonl")
    assert [line["line"] for line in lines] == ["click 10 20", 'type "hi"']
    assert lines[0]["after"] == "seq=2 windows=4"
    assert lines[0]["verified"] is True and lines[1]["verified"] is False
    assert book.verify() is None


def test_a_failed_action_is_written_too(tmp_path: Path) -> None:
    book = Journal(tmp_path / "journal.jsonl", clock=lambda: 1.0)
    book.record("click 10 20", detail="element_disabled: that element is disabled right now", sent=False)
    line = records(tmp_path / "journal.jsonl")[0]
    assert line["sent"] is False and line["verified"] is False
    assert "element_disabled" in line["detail"]


def test_an_edited_line_is_caught_at_its_own_number(tmp_path: Path) -> None:
    path = tmp_path / "journal.jsonl"
    book = Journal(path, clock=lambda: 1.0)
    book.record("click 10 20", sent=True)
    book.record('type "hi"', sent=True)
    book.record("press return", sent=True)
    raw = path.read_text(encoding="utf-8").splitlines()
    second = json.loads(raw[1])
    second["line"] = 'type "hello"'
    raw[1] = json.dumps(second, sort_keys=True, separators=(",", ":"))
    path.write_text("\n".join(raw) + "\n", encoding="utf-8")
    assert Journal(path).verify() == 2


def test_a_deleted_line_is_caught_at_the_line_that_no_longer_follows(tmp_path: Path) -> None:
    path = tmp_path / "journal.jsonl"
    book = Journal(path, clock=lambda: 1.0)
    for line in ("click 10 20", 'type "hi"', "press return"):
        book.record(line, sent=True)
    raw = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join([raw[0], raw[2]]) + "\n", encoding="utf-8")
    assert Journal(path).verify() == 2


def test_a_reordered_file_is_caught(tmp_path: Path) -> None:
    path = tmp_path / "journal.jsonl"
    book = Journal(path, clock=lambda: 1.0)
    for line in ("click 10 20", "click 30 40"):
        book.record(line, sent=True)
    raw = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join(reversed(raw)) + "\n", encoding="utf-8")
    assert Journal(path).verify() == 1


def test_a_second_open_continues_the_chain(tmp_path: Path) -> None:
    path = tmp_path / "journal.jsonl"
    first = Journal(path, clock=lambda: 1.0)
    first.record("click 10 20", sent=True)
    second = Journal(path, clock=lambda: 2.0)
    second.record("press return", sent=True)
    assert second.verify() is None
    assert records(path)[1]["prev"] == records(path)[0]["hash"]


def test_the_first_line_starts_from_the_genesis_value(tmp_path: Path) -> None:
    path = tmp_path / "journal.jsonl"
    Journal(path, clock=lambda: 1.0).record("click 10 20")
    assert records(path)[0]["prev"] == GENESIS
    assert records(path)[0]["hash"] == digest({k: v for k, v in records(path)[0].items() if k != "hash"}, GENESIS)


def test_the_loop_writes_one_line_per_action_it_ran(tmp_path: Path) -> None:
    written: list[dict[str, Any]] = []
    turns: list[list[Any]] = [[parse("click 10 20"), parse("press return")], [parse('done "saved it"')]]

    def decide(frame: Frame, task: str, said: Any, turn: Any = None) -> list[Any]:
        return turns.pop(0) if turns else [parse('done "finished"')]

    def execute(item: Any) -> Outcome:
        return Outcome(True, verified=True)

    engine = EngineLoop(
        capture=Frames([moved(1), moved(2), moved(3)]),
        decide=decide,
        execute=execute,
        journal=written.append,
        # This is about the journal, not about Return: the client says the field owns its
        # submit, so the press runs and is written like any other line.
        focus_role=lambda: "AXSearchField",
    )
    engine.run("send the form")
    assert [entry["line"] for entry in written] == ["click 10 20", "press return"]
    # The first action has no screen before it: the run started on that frame.
    assert written[0]["before"] == ""
    assert written[0]["after"].startswith("seq=")
    assert written[0]["sent"] is True and written[0]["verified"] is True


def test_the_loop_writes_nothing_when_it_has_nowhere_to_write(tmp_path: Path) -> None:
    """No journal means no file, and the run behaves exactly as it did before."""
    turns: list[list[Any]] = [[parse("click 10 20")], [parse('done "saved it"')]]

    def decide(frame: Frame, task: str, said: Any, turn: Any = None) -> list[Any]:
        return turns.pop(0) if turns else [parse('done "finished"')]

    engine = EngineLoop(
        capture=Frames([moved(1), moved(2)]), decide=decide, execute=lambda item: Outcome(True, verified=True)
    )
    engine.run("send the form")
    assert not (tmp_path / "journal.jsonl").exists()


def test_the_screen_description_never_carries_the_picture() -> None:
    """A journal is text: the frame's own words, and never the JPEG."""
    said = screen_says(moved(7))
    assert said == "seq=7 windows=3 changed=[0, 0, 900, 700]"
    assert screen_says(None) == ""


def test_the_served_planner_writes_a_redacted_action_journal_whether_or_not_run_logging_is_on(
    tmp_path, monkeypatch
) -> None:
    """The journal is the record of the work, so it is not a side effect of a log switch.

    `log_sessions` turns on one JSONL timing log per app session. The action journal used
    to ride on it, which meant a default install recorded nothing about what the agent
    did and undo had nothing to read. Both answers are checked here: the journal is
    written either way, and the key in the line is still redacted at the writer.
    """
    from drishti.config import Config
    from drishti.server.session import Session
    from tests.test_engine_vendored_parity import Provider

    monkeypatch.delenv("DRISHTI_ENGINE", raising=False)
    key = "fixture-provider-secret-not-real"
    monkeypatch.setenv("DRISHTI_TEST_API_KEY", key)
    data = {"line": f'type "{key}"', "detail": f"adapter echoed {key}", "sent": True}
    for run_logging in (False, True):
        home = tmp_path / str(run_logging)
        runs = home / "runs"
        path = runs / "journal.jsonl"
        session = Session(
            Config(data_dir=str(home), runs_dir=str(runs), log_sessions=run_logging, provider="fake:plan")
        )
        try:
            journal = session.brain(model=Provider([]), planning=True)._journal()
            assert journal is not None
            journal(data)
            assert key not in path.read_text(encoding="utf-8")
            written = list(records(path))
            assert written[0]["line"] == 'type "[redacted]"'
            assert written[0]["detail"] == "adapter echoed [redacted]"
            assert Journal(path).verify() is None
        finally:
            if session.telemetry is not None:
                session.telemetry.close()


def test_two_open_writers_chain_interleaved_appends(tmp_path: Path) -> None:
    path = tmp_path / "journal.jsonl"
    first, second = Journal(path), Journal(path)
    a = first.record("move 5 5")
    b = second.record("move 10 10")
    c = first.record("move 15 15")
    assert b["prev"] == a["hash"] and c["prev"] == b["hash"]
    assert Journal(path).verify() is None
    assert [entry["line"] for entry in records(path)] == ["move 5 5", "move 10 10", "move 15 15"]


def _write_in_child(path: Path, both_ready: Any, lane: int) -> None:
    writer = Journal(path)
    for index in range(8):
        both_ready.wait()
        writer.record(f"move {lane} {index}")


def test_separate_processes_share_the_journal_lock(tmp_path: Path) -> None:
    from multiprocessing import get_context

    path = tmp_path / "journal.jsonl"
    ctx = get_context("spawn")
    ready = ctx.Barrier(2, timeout=10)
    children = [ctx.Process(target=_write_in_child, args=(path, ready, lane)) for lane in (1, 2)]
    try:
        for child in children:
            child.start()
        for child in children:
            child.join(timeout=15)
        assert [child.exitcode for child in children] == [0, 0]
    finally:
        for child in children:
            if child.is_alive():
                child.terminate()
                child.join()
    assert Journal(path).verify() is None
    assert {entry["line"] for entry in records(path)} == {
        f"move {lane} {index}" for lane in (1, 2) for index in range(8)
    }


def test_a_reported_lock_failure_does_not_append(tmp_path: Path, monkeypatch) -> None:
    import pytest

    from drishti.engine import journal

    path = tmp_path / "journal.jsonl"
    monkeypatch.setattr(journal, "fcntl", None)
    monkeypatch.setattr(journal, "msvcrt", None)
    with pytest.raises(OSError, match="cannot lock"):
        Journal(path).record("move 5 5")
    assert not path.exists()


def test_a_large_unicode_record_is_one_journal_line(tmp_path: Path) -> None:
    path = tmp_path / "journal.jsonl"
    writer = Journal(path)
    text = "తెలుగు\u2028" * 2000
    first = writer.record(text)
    assert writer.record("move 5 5")["prev"] == first["hash"]
    assert Journal(path).verify() is None
    assert [entry["line"] for entry in records(path)] == [text, "move 5 5"]


def test_an_incomplete_tail_is_not_extended(tmp_path: Path) -> None:
    import pytest

    path = tmp_path / "journal.jsonl"
    writer = Journal(path)
    original = b'{"fixture":"incomplete"'
    path.write_bytes(original)
    with pytest.raises(OSError, match="last record is invalid"):
        writer.record("move 5 5")
    assert path.read_bytes() == original
