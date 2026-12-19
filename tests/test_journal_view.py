"""Looking back at what the agent did, without the look being able to do anything.

The journal is written by the loop and verified by `tests/test_journal.py`. This is
the reader: it opens the file, checks the chain line by line, and prints the lines or
writes a page. What these tests hold is that reading is all it does - that it imports
nothing that can send an input, call a model or reach a network; that it writes no
file but the page it was asked for; that it leaves the journal exactly as it found it;
and that the page it writes holds every line once, in order, with no script, link,
form or remote reference that could fetch or submit anything.

They also hold the two places where a replay could lie: a line with no frame evidence
is named as such rather than filled in from the line above, and a line whose hash does
not match is named at its own number and still shown, because a replay that hid a
tampered line would be worth less than the file it read.
"""

from __future__ import annotations

import ast
import hashlib
import json
import socket
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from drishti import cli
from drishti.engine.journal import Journal, records
from drishti.journal_view import (
    EDITED,
    FIRST,
    FOLLOWS,
    NO_FRAME_EVIDENCE,
    ORPHAN,
    UNCHECKED,
    as_dict,
    changed_between,
    control_note,
    moment,
    read,
    render_html,
    render_text,
    write_html,
)

# The whole of what the reader is allowed to reach. Anything that could post an input,
# ask a model or open a socket has to appear here before it can appear in the module,
# which makes adding one a decision a reviewer sees rather than an import nobody reads.
ALLOWED_IMPORTS = {
    "__future__",
    "hashlib",
    "html",
    "json",
    "re",
    "time",
    "collections.abc",
    "dataclasses",
    "datetime",
    "pathlib",
    "drishti.engine.journal",
    # The named-against-pixel count, read from the records' own `by` field. It is here
    # because it is the same kind of module as the journal: no socket, no subprocess, no
    # model, no input, stdlib only - `test_naming_by_line.py` holds it to that.
    "drishti.engine.naming",
}


def a_journal(path: Path, *, clock: Any = None) -> Path:
    """A journal the loop could have written: four actions, one of them failed."""
    book = Journal(path, clock=clock or (lambda: 1000.0))
    book.record(
        "click #3",
        after="seq=12 windows=4 changed=[0, 0, 900, 700]",
        sent=True,
        detail="sent click #3",
    )
    book.record(
        'type #5 "invoice-2026-12"',
        before="seq=12 windows=4 changed=[812, 96, 1100, 140]",
        after="seq=13 windows=4 changed=[812, 96, 1100, 140]",
        sent=True,
        verified=True,
        detail="sent type #5, and the field shows it",
    )
    book.record(
        "click #9",
        before="seq=13 windows=4 changed=[812, 96, 1100, 140]",
        after="seq=13 windows=4 changed=[]",
        sent=False,
        detail="element_disabled: that element is disabled right now",
    )
    book.record(
        "press return",
        before="seq=13 windows=4 changed=[]",
        after="seq=14 windows=5 changed=[400, 300, 980, 720]",
        sent=True,
        detail="sent press return",
    )
    return path


# --------------------------------------------------------------- what it reads


def test_the_reader_reads_the_file_the_loop_writes(tmp_path: Path) -> None:
    """The fields on the page are the fields in the file, and nothing is invented."""
    path = a_journal(tmp_path / "journal.jsonl")
    replay = read(path)
    written = records(path)
    assert replay.missing is False
    assert [step.line for step in replay.steps] == [entry["line"] for entry in written]
    assert [step.verified for step in replay.steps] == [entry["verified"] for entry in written]
    assert [step.digest for step in replay.steps] == [entry["hash"] for entry in written]
    assert replay.broken_at is None
    assert replay.chain == "intact across 4 lines"
    assert replay.digest == hashlib.sha256(path.read_bytes()).hexdigest()
    assert [step.verdict for step in replay.steps] == [FIRST, FOLLOWS, FOLLOWS, FOLLOWS]


def test_a_missing_journal_is_said_and_no_page_is_written(tmp_path: Path) -> None:
    """Nothing to read is a sentence, not an empty page that looks like a run."""
    replay = read(tmp_path / "not-there.jsonl")
    assert replay.missing is True and replay.steps == ()
    assert render_text(replay).startswith("no journal at")
    out = tmp_path / "page.html"
    args = cli.build_parser().parse_args(["journal", str(tmp_path / "not-there.jsonl"), "--html", str(out)])
    assert cli.cmd_journal(args) == 1
    assert not out.exists()


def test_a_window_of_time_or_a_count_narrows_without_changing_a_line(tmp_path: Path) -> None:
    """Choosing lines is a filter over what is there: numbers, verdicts, fields stay."""
    path = tmp_path / "journal.jsonl"
    times = iter([100.0, 200.0, 300.0, 400.0])
    a_journal(path, clock=lambda: next(times))
    replay = read(path)
    last_two = replay.within(last=2)
    assert [step.number for step in last_two.steps] == [3, 4]
    assert [step.digest for step in last_two.steps] == [step.digest for step in replay.steps[2:]]
    middle = replay.within(since=150.0, until=350.0)
    assert [step.number for step in middle.steps] == [2, 3]
    # A break outside the window is still reported: a narrowed view cannot look cleaner
    # than the file it came from.
    raw = path.read_text(encoding="utf-8").splitlines()
    entry = json.loads(raw[0])
    entry["line"] = "click #4"
    raw[0] = json.dumps(entry, sort_keys=True, separators=(",", ":"))
    path.write_text("\n".join(raw) + "\n", encoding="utf-8")
    narrowed = read(path).within(since=250.0)
    assert [step.number for step in narrowed.steps] == [3, 4]
    assert narrowed.broken_at == 1
    assert narrowed.chain == "broken at line 1"


def test_a_time_is_read_as_the_local_clock_the_journal_writes(tmp_path: Path) -> None:
    """--since and --until are wall-clock times, and a time with no date is refused."""
    assert moment("2026-12-18T07:12") == datetime.fromisoformat("2026-12-18T07:12").timestamp()
    with pytest.raises(ValueError):
        moment("07:12")


# ------------------------------------------------------- what a line can claim


def test_a_line_with_no_frame_evidence_says_so_instead_of_filling_it_in(tmp_path: Path) -> None:
    """The first line of a run has no frame before it; the page says that, not a guess."""
    path = tmp_path / "journal.jsonl"
    Journal(path, clock=lambda: 1.0).record("click 10 20", sent=True)
    replay = read(path)
    assert replay.steps[0].has_frame is False
    assert replay.steps[0].change == NO_FRAME_EVIDENCE
    text = render_text(replay)
    assert NO_FRAME_EVIDENCE in text
    # A line that has one frame and not the other says which one is missing.
    assert "before  not recorded" in render_text(read(a_journal(tmp_path / "second.jsonl")))
    page = render_html(replay)
    assert NO_FRAME_EVIDENCE in page
    assert "screen before" not in page  # no empty before/after pair is drawn


def test_what_changed_is_worked_out_from_the_two_frame_strings(tmp_path: Path) -> None:
    """The change sentence is arithmetic on the two strings, and only that."""
    assert (
        changed_between(
            "seq=1 windows=3 changed=none", "seq=2 windows=4 changed=[0, 0, 900, 700]"
        )
        == "sequence 1 -> 2; windows 3 -> 4; changed area none -> [0, 0, 900, 700]"
    )
    assert changed_between("seq=7 windows=2 changed=[]", "seq=8 windows=2 changed=[]") == "sequence 7 -> 8"
    assert changed_between("seq=9 windows=2 changed=[]", "seq=9 windows=2 changed=[]") == (
        "the frame said the same thing before and after"
    )
    assert changed_between("", "seq=2 windows=4 changed=none") == (
        "the journal recorded a frame after this line and none before it"
    )
    assert changed_between("", "") == NO_FRAME_EVIDENCE


def test_the_element_note_names_what_the_journal_does_not_keep() -> None:
    """A line on an element carries its number; the control's name is not in the file."""
    assert control_note("click #3") == "element #3: the journal keeps the number, not the control's name"
    assert control_note('type #12 "600"').startswith("element #12")
    assert control_note("click 640 420") == ""
    assert control_note("press ctrl+s") == ""


def test_an_edited_line_is_named_at_its_own_number_and_still_shown(tmp_path: Path) -> None:
    """A replay that hid the tampered line would be worth less than the file."""
    path = a_journal(tmp_path / "journal.jsonl")
    raw = path.read_text(encoding="utf-8").splitlines()
    entry = json.loads(raw[1])
    entry["line"] = 'type #5 "invoice-2027-01"'
    raw[1] = json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    path.write_text("\n".join(raw) + "\n", encoding="utf-8")

    replay = read(path)
    assert replay.broken_at == 2
    assert replay.steps[1].verdict == EDITED
    assert replay.steps[1].line == 'type #5 "invoice-2027-01"'
    assert [step.verdict for step in replay.steps[2:]] == [UNCHECKED, UNCHECKED]
    text = render_text(replay)
    assert "chain   its hash does not match its content" in text
    assert "broken at line 2" in text
    page = render_html(replay)
    assert "invoice-2027-01" in page and "broken at line 2" in page


def test_a_removed_line_is_named_and_the_rest_cannot_be_placed(tmp_path: Path) -> None:
    """A deleted line breaks the chain at the record that no longer follows."""
    path = a_journal(tmp_path / "journal.jsonl")
    raw = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join([raw[0], raw[2], raw[3]]) + "\n", encoding="utf-8")
    replay = read(path)
    assert replay.broken_at == 2
    assert replay.steps[1].verdict == ORPHAN
    assert [step.number for step in replay.steps] == [1, 2, 3]
    assert "a line was removed or moved" in render_text(replay)


def test_a_line_that_is_not_a_record_is_shown_as_it_stands(tmp_path: Path) -> None:
    """A line a reader cannot parse is quoted, not skipped."""
    path = a_journal(tmp_path / "journal.jsonl")
    with path.open("a", encoding="utf-8") as handle:
        handle.write("this was edited in by hand\n")
    replay = read(path)
    assert replay.steps[-1].verdict == "this is not a record the file can read"
    assert "this was edited in by hand" in render_html(replay)
    assert "this was edited in by hand" in render_text(replay)


# ------------------------------------------------------------- what it may not do


def test_the_reader_imports_nothing_that_can_act() -> None:
    """The import list is the proof: no socket, no subprocess, no model, no input."""
    tree = ast.parse(Path("src/drishti/journal_view.py").read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert imported == ALLOWED_IMPORTS, imported ^ ALLOWED_IMPORTS
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    calls = {node.func.id for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    assert not names & {"eval", "exec", "__import__", "compile"}
    assert "open" not in calls, "the module writes through Path, so every write is one call site"


def test_the_desktop_and_the_network_are_trapped_and_a_replay_still_renders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Everything that could send, ask or connect raises, and reading still works."""
    path = a_journal(tmp_path / "journal.jsonl")
    fired: list[str] = []

    def trap(name: str) -> Any:
        def raise_it(*args: Any, **kwargs: Any) -> Any:
            fired.append(name)
            raise AssertionError(f"replay reached {name}")

        return raise_it

    monkeypatch.setattr(socket, "socket", trap("socket.socket"))
    monkeypatch.setattr(socket, "create_connection", trap("socket.create_connection"))
    monkeypatch.setattr(subprocess, "Popen", trap("subprocess.Popen"))
    monkeypatch.setattr(Journal, "record", trap("Journal.record"))
    monkeypatch.setattr(Journal, "record_from", trap("Journal.record_from"))

    replay = read(path)
    assert "click #3" in render_text(replay)
    page = write_html(replay, tmp_path / "page.html")
    assert page.exists() and "press return" in page.read_text(encoding="utf-8")
    assert fired == []


def test_replay_leaves_the_journal_exactly_as_it_found_it(tmp_path: Path) -> None:
    """Read-only: same bytes, same size, no lock file, and one page where asked."""
    folder = tmp_path / "runs"
    path = a_journal(folder / "journal.jsonl")
    before = path.read_bytes()
    listed = sorted(entry.name for entry in folder.iterdir())
    args = cli.build_parser().parse_args(["journal", str(path), "--html", str(tmp_path / "out" / "page.html")])
    assert cli.cmd_journal(args) == 0
    assert path.read_bytes() == before
    assert sorted(entry.name for entry in folder.iterdir()) == listed
    # The writer's own sidecar lock is the only other file in the folder, and replay
    # neither takes it nor changes it.
    lock = folder / "journal.jsonl.lock"
    assert lock.exists() and lock.read_bytes() == b""
    assert (tmp_path / "out" / "page.html").is_file()


def test_the_page_cannot_reach_or_submit_anything(tmp_path: Path) -> None:
    """No script, no link, no form, no image, no remote font: nothing to fetch or send."""
    path = a_journal(tmp_path / "journal.jsonl")
    page = render_html(read(path))
    for forbidden in ("<script", "src=", "href=", "<link", "<form", "<img", "http://", "https://", "@import", "url("):
        assert forbidden not in page, forbidden
    assert '<meta charset="utf-8">' in page


def test_a_line_that_holds_markup_is_shown_as_text(tmp_path: Path) -> None:
    """A journal holds what was typed, so a typed tag is escaped on the page."""
    path = tmp_path / "journal.jsonl"
    Journal(path, clock=lambda: 1.0).record('type "<script>alert(1)</script>"', sent=True)
    page = render_html(read(path))
    assert "<script>" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page


# ------------------------------------------------------------------ the command


def test_the_command_prints_the_replay_it_read(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The command prints the file's lines, in order, with the chain it found."""
    path = a_journal(tmp_path / "journal.jsonl")
    args = cli.build_parser().parse_args(["journal", str(path)])
    assert cli.cmd_journal(args) == 0
    printed = capsys.readouterr().out
    assert printed.startswith(str(path))
    assert "4 actions" in printed and "chain intact across 4 lines" in printed
    assert printed.index("click #3") < printed.index("press return")


def test_the_command_writes_the_page_and_says_where(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """--html writes one file and names it, so the person can open it."""
    path = a_journal(tmp_path / "journal.jsonl")
    out = tmp_path / "page.html"
    args = cli.build_parser().parse_args(["journal", str(path), "--html", str(out)])
    assert cli.cmd_journal(args) == 0
    printed = capsys.readouterr().out
    assert str(out) in printed
    assert "4 actions, chain intact across 4 lines" in printed
    assert out.read_text(encoding="utf-8").startswith("<!doctype html>")


def test_the_command_can_answer_a_caller_in_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The fields a caller wants are the fields the page shows."""
    path = a_journal(tmp_path / "journal.jsonl")
    args = cli.build_parser().parse_args(["journal", str(path), "--json"])
    assert cli.cmd_journal(args) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["actions"] == 4 and data["chain"] == "intact across 4 lines"
    assert [line["line"] for line in data["lines"]][0] == "click #3"
    assert data["lines"][2]["sent"] is False
    assert data == as_dict(read(path))


def test_a_bad_count_or_a_bad_time_is_refused_before_anything_is_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A mistake in the arguments is a sentence, not a page."""
    path = a_journal(tmp_path / "journal.jsonl")
    for argv, expected in (
        (["journal", str(path), "--last", "-2"], "not a count"),
        (["journal", str(path), "--since", "07:12"], "is not a time with a date"),
    ):
        args = cli.build_parser().parse_args(argv)
        assert cli.cmd_journal(args) == 2
        assert expected in capsys.readouterr().err
