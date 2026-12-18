"""Taking back the last action, and saying plainly when it cannot be taken back.

The journal says what the agent did; this is the other half of the same promise. What
these tests hold:

* a typed line is taken back exactly - one backspace per character, the field read
  before the first press and after every one of them, and the reversal written into
  the same journal as its own line, with the chain still verifying afterwards;
* nothing is ever deleted that the agent did not type: a field that reads something
  else, a caret that is not at the end, a selection, a field nothing can read, and a
  field at the client's reporting limit are each a refusal, and the refusal is written
  down too;
* a click, a key press, a drag and an open say why they cannot be taken back instead of
  pretending, and a click that changed nothing is passed over so that the last thing
  still on the machine is the one before it;
* `--last N` walks back newest first and stops at the first wall, because undoing an
  older action while a newer one stands leaves the machine in a state neither the
  person nor the log can describe.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from drishti.engine.decide import parse
from drishti.engine.gate import Frame
from drishti.engine.journal import Journal, records
from drishti.engine.loop import EngineLoop, Outcome
from drishti.engine.undo import CLIENT_TEXT_LIMIT, Field, Undoer, entries, preview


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


class Desk:
    """A field, and the keys posted into it, so undo can be tested without a desktop."""

    def __init__(self, text: str = "", *, caret: int | None = -1, removes: str = "last") -> None:
        self.text = text
        self.caret = len(text) if caret == -1 else caret
        self.removes = removes
        self.presses: list[str] = []
        self.refusal: str | None = None

    def read(self) -> Field | None:
        return Field(self.text, self.caret)

    def send(self, key: str) -> str | None:
        if self.refusal is not None:
            return self.refusal
        self.presses.append(key)
        if self.text:
            self.text = self.text[:-1] if self.removes == "last" else self.text[1:]
        self.caret = len(self.text)
        return None


def typed(
    book: Journal,
    text: str,
    *,
    before: str = "",
    shown: str | None = None,
    verb: str = "type",
    at_end: bool = True,
    capped: bool = False,
    read_back: bool = True,
    screen: tuple[str, str] = ("seq=1 windows=1", "seq=2 windows=1"),
) -> None:
    """One typed line in the journal, with the evidence the adapter records for it."""
    field_after = (before + text) if shown is None else shown
    book.record(
        f'{verb} "{text}"',
        before=screen[0],
        after=screen[1],
        sent=True,
        verified=True,
        action={
            "verb": verb,
            "typed_chars": len(text),
            "text_at_end": at_end,
            "capped": capped,
            "field_before": before if at_end else None,
            "field_after": field_after if read_back else None,
        },
    )


def acted(
    book: Journal,
    line: str,
    *,
    before: str = "seq=1 windows=1",
    after: str = "seq=2 windows=2",
    verb: str = "",
) -> None:
    book.record(line, before=before, after=after, sent=True, action={"verb": verb or line.split(" ", 1)[0]})


# -- a typed line, taken back -------------------------------------------------


def test_a_typed_line_is_taken_back_one_backspace_per_character(tmp_path: Path) -> None:
    book = Journal(tmp_path / "journal.jsonl", clock=lambda: 1.0)
    typed(book, "hello")
    desk = Desk("hello")
    taken = Undoer(book, desk.send, desk.read).undo()
    assert desk.presses == ["backspace"] * 5
    assert desk.text == ""
    assert taken[0].sent is True and taken[0].verified is True
    assert "took it back" in taken[0].sentence


def test_only_what_the_line_typed_comes_off_the_field(tmp_path: Path) -> None:
    """A field that already held a sentence keeps it: the presses stop where the typing began."""
    book = Journal(tmp_path / "journal.jsonl", clock=lambda: 1.0)
    typed(book, "world", before="hello ")
    desk = Desk("hello world")
    taken = Undoer(book, desk.send, desk.read).undo()
    assert desk.presses == ["backspace"] * 5
    assert desk.text == "hello "
    assert taken[0].verified is True


def test_the_reversal_is_its_own_line_in_the_same_journal(tmp_path: Path) -> None:
    path = tmp_path / "journal.jsonl"
    book = Journal(path, clock=lambda: 1.0)
    typed(book, "hi")
    desk = Desk("hi")
    Undoer(book, desk.send, desk.read).undo()
    lines = records(path)
    assert len(lines) == 2
    assert lines[1]["line"].startswith("undo: ")
    assert lines[1]["action"]["verb"] == "undo"
    assert lines[1]["detail"] == 'takes back: type "hi"'
    assert lines[1]["sent"] is True and lines[1]["verified"] is True
    assert Journal(path).verify() is None


# -- what is never deleted ----------------------------------------------------


def test_nothing_is_sent_when_the_field_does_not_read_what_the_typing_left(tmp_path: Path) -> None:
    path = tmp_path / "journal.jsonl"
    book = Journal(path, clock=lambda: 1.0)
    typed(book, "hello")
    desk = Desk("hello, and then a person typed more")
    taken = Undoer(book, desk.send, desk.read).undo()
    assert desk.presses == []
    assert desk.text == "hello, and then a person typed more"
    assert taken[0].sent is False
    assert "did not delete anything" in taken[0].sentence
    # The refusal is in the log too: a journal that shows the action and not the
    # refusal to take it back is the half-truth this exists to fix.
    assert records(path)[-1]["line"].startswith("undo: ")
    assert records(path)[-1]["sent"] is False


def test_nothing_is_sent_when_no_field_can_be_read(tmp_path: Path) -> None:
    book = Journal(tmp_path / "journal.jsonl", clock=lambda: 1.0)
    typed(book, "hello")
    desk = Desk("hello")
    taken = Undoer(book, desk.send, None).undo()
    assert desk.presses == []
    assert "cannot tell whether my text is still there" in taken[0].sentence


def test_nothing_is_sent_when_the_caret_is_not_at_the_end(tmp_path: Path) -> None:
    book = Journal(tmp_path / "journal.jsonl", clock=lambda: 1.0)
    typed(book, "hello")
    desk = Desk("hello", caret=2)
    taken = Undoer(book, desk.send, desk.read).undo()
    assert desk.presses == []
    assert "caret is not at the end" in taken[0].sentence


def test_nothing_is_sent_when_there_is_a_selection_instead_of_a_caret(tmp_path: Path) -> None:
    book = Journal(tmp_path / "journal.jsonl", clock=lambda: 1.0)
    typed(book, "hello")
    desk = Desk("hello", caret=None)
    taken = Undoer(book, desk.send, desk.read).undo()
    assert desk.presses == []
    assert "cannot tell where the caret is" in taken[0].sentence


def test_a_backspace_that_does_not_remove_the_last_character_stops_the_reversal(tmp_path: Path) -> None:
    """An app that deletes somewhere else, or reformats, is not one this will keep pressing."""
    book = Journal(tmp_path / "journal.jsonl", clock=lambda: 1.0)
    typed(book, "hello")
    desk = Desk("hello", removes="first")
    taken = Undoer(book, desk.send, desk.read).undo()
    assert desk.presses == ["backspace"]
    assert desk.text == "ello"
    assert taken[0].verified is False
    assert "did not lose the character at the end" in taken[0].sentence


def test_a_refused_backspace_is_reported_and_not_counted(tmp_path: Path) -> None:
    book = Journal(tmp_path / "journal.jsonl", clock=lambda: 1.0)
    typed(book, "hello")
    desk = Desk("hello")
    desk.refusal = "no_target_app: this client has no desktop to act on"
    taken = Undoer(book, desk.send, desk.read).undo()
    assert desk.presses == []
    assert taken[0].verified is False and taken[0].sent is False
    assert "no_target_app" in taken[0].sentence


# -- what cannot be taken back, and what had nothing to put back --------------


def test_a_click_that_changed_the_screen_cannot_be_taken_back(tmp_path: Path) -> None:
    book = Journal(tmp_path / "journal.jsonl", clock=lambda: 1.0)
    acted(book, "click 10 20", before="seq=1 windows=2", after="seq=2 windows=3")
    desk = Desk("")
    taken = Undoer(book, desk.send, desk.read).undo()
    assert desk.presses == []
    assert "belongs to the app" in taken[0].sentence


def test_a_click_that_changed_nothing_is_passed_over_and_the_typing_behind_it_comes_back(tmp_path: Path) -> None:
    book = Journal(tmp_path / "journal.jsonl", clock=lambda: 1.0)
    typed(book, "hi")
    acted(book, "click 10 20", before="seq=2 windows=1", after="seq=2 windows=1")
    desk = Desk("hi")
    taken = Undoer(book, desk.send, desk.read).undo(last=2)
    assert len(taken) == 2
    assert "nothing to put back" in taken[0].sentence
    assert desk.text == "" and taken[1].verified is True


def test_a_key_press_says_it_cannot_be_taken_back(tmp_path: Path) -> None:
    book = Journal(tmp_path / "journal.jsonl", clock=lambda: 1.0)
    acted(book, "press return")
    desk = Desk("")
    taken = Undoer(book, desk.send, desk.read).undo()
    assert desk.presses == []
    assert "a key press goes to the app" in taken[0].sentence


def test_a_drag_and_an_open_each_say_why(tmp_path: Path) -> None:
    for line, reason in (
        ("drag 1 2 30 40", "cannot put them back"),
        ("open notepad", "could lose work"),
        ("scroll 10 10 0 -3", "moved its own view"),
    ):
        book = Journal(tmp_path / f"{line.split()[0]}.jsonl", clock=lambda: 1.0)
        acted(book, line)
        taken = Undoer(book, Desk().send, Desk().read).undo()
        assert reason in taken[0].sentence, line


def test_a_typing_with_no_read_back_is_refused(tmp_path: Path) -> None:
    book = Journal(tmp_path / "journal.jsonl", clock=lambda: 1.0)
    typed(book, "hello", read_back=False)
    taken = Undoer(book, Desk("hello").send, Desk("hello").read).undo()
    assert "nothing read the field back" in taken[0].sentence


def test_text_in_the_middle_of_the_field_is_refused(tmp_path: Path) -> None:
    book = Journal(tmp_path / "journal.jsonl", clock=lambda: 1.0)
    typed(book, "hello", shown="hello world", at_end=False)
    taken = Undoer(book, Desk("hello world").send, Desk("hello world").read).undo()
    assert "not at the end of the field" in taken[0].sentence


def test_a_field_at_the_clients_reporting_limit_is_refused(tmp_path: Path) -> None:
    """The client hands back at most 200 characters, so a cut string has no knowable prefix."""
    book = Journal(tmp_path / "journal.jsonl", clock=lambda: 1.0)
    long = "x" * CLIENT_TEXT_LIMIT
    typed(book, "hi", shown=long, at_end=False, capped=True)
    taken = Undoer(book, Desk(long).send, Desk(long).read).undo()
    assert f"at most {CLIENT_TEXT_LIMIT} characters" in taken[0].sentence


# -- the last few, in order ---------------------------------------------------


def test_three_actions_are_taken_back_newest_first(tmp_path: Path) -> None:
    path = tmp_path / "journal.jsonl"
    book = Journal(path, clock=lambda: 1.0)
    typed(book, "one")
    typed(book, "two", before="one")
    typed(book, "three", before="onetwo")
    desk = Desk("onetwothree")
    taken = Undoer(book, desk.send, desk.read).undo(last=3)
    assert desk.text == ""
    assert len(taken) == 3 and all(item.verified for item in taken)
    written = [row["detail"] for row in records(path) if row["line"].startswith("undo: ")]
    assert written == ['takes back: type "three"', 'takes back: type "two"', 'takes back: type "one"']


def test_the_walk_stops_at_the_first_action_that_cannot_be_taken_back(tmp_path: Path) -> None:
    book = Journal(tmp_path / "journal.jsonl", clock=lambda: 1.0)
    typed(book, "one")
    acted(book, "press return")
    typed(book, "three", before="one")
    desk = Desk("onethree")
    taken = Undoer(book, desk.send, desk.read).undo(last=3)
    # The typing that was last comes back; the key press stops the walk, and the typing
    # before it is left alone rather than reversed out of order.
    assert desk.text == "one"
    assert len(taken) == 2
    assert taken[1].sent is False and "a key press goes to the app" in taken[1].sentence


def test_an_undo_cannot_be_undone(tmp_path: Path) -> None:
    book = Journal(tmp_path / "journal.jsonl", clock=lambda: 1.0)
    typed(book, "hi")
    desk = Desk("hi")
    Undoer(book, desk.send, desk.read).undo()
    again = Undoer(book, desk.send, desk.read).undo()
    assert "undoing an undo is a redo" in again[0].sentence
    assert desk.presses == ["backspace"] * 2


def test_a_preview_sends_and_writes_nothing(tmp_path: Path) -> None:
    path = tmp_path / "journal.jsonl"
    book = Journal(path, clock=lambda: 1.0)
    typed(book, "hi")
    before = path.read_text(encoding="utf-8")
    planned = preview(book, 1)
    assert planned[0].sentence == "press 2 backspaces, which takes back the text this line typed"
    assert path.read_text(encoding="utf-8") == before


def test_a_field_whose_text_is_redacted_still_compares(tmp_path: Path) -> None:
    """The journal redacts on the way out; the live read is redacted the same way."""
    path = tmp_path / "journal.jsonl"
    book = Journal(path, clock=lambda: 1.0)
    secret = "a" * 40  # a bare hex run of 40 is redacted by drishti.redact
    typed(book, secret, before="key ")
    assert secret not in path.read_text(encoding="utf-8")
    desk = Desk("key " + secret)
    taken = Undoer(book, desk.send, desk.read).undo()
    assert taken[0].verified is True
    assert desk.text == "key "


def test_silent_lines_do_not_use_up_the_last_count(tmp_path: Path) -> None:
    book = Journal(tmp_path / "journal.jsonl", clock=lambda: 1.0)
    typed(book, "hi")
    acted(book, 'say "on it"')
    acted(book, 'done "typed it"')
    assert [entry.verb for entry in entries(records(book.path))][-2:] == ["say", "done"]
    desk = Desk("hi")
    taken = Undoer(book, desk.send, desk.read).undo()
    assert taken[0].verified is True


# -- the loop and the adapter put the evidence on the line --------------------


def test_the_loop_puts_the_verbs_evidence_on_the_journal_line(tmp_path: Path) -> None:
    written: list[dict[str, Any]] = []
    turns: list[list[Any]] = [[parse('type "hello"')], [parse('done "typed it"')]]

    def decide(frame: Frame, task: str, said: Any, turn: Any = None) -> list[Any]:
        return turns.pop(0) if turns else [parse('done "finished"')]

    def execute(item: Any) -> Outcome:
        return Outcome(
            True,
            verified=True,
            shown="hello",
            undo={
                "typed_chars": 5,
                "text_at_end": True,
                "capped": False,
                "field_before": "",
                "field_after": "hello",
            },
        )

    engine = EngineLoop(
        capture=Frames([moved(1), moved(2)]),
        decide=decide,
        execute=execute,
        journal=written.append,
    )
    engine.run("type hello")
    assert written[0]["action"]["verb"] == "type"
    assert written[0]["action"]["typed_chars"] == 5
    assert written[0]["action"]["field_after"] == "hello"


def test_the_evidence_is_a_prefix_of_the_field_and_the_count_is_characters() -> None:
    from drishti.engine.undo import typing_evidence

    whole = typing_evidence("hello", "hello")
    assert whole == {"typed_chars": 5, "text_at_end": True, "capped": False, "field_before": "", "field_after": "hello"}

    after_words = typing_evidence("hello", "say hello")
    assert after_words["text_at_end"] is True and after_words["field_before"] == "say "

    middle = typing_evidence("hello", "hello there")
    assert middle["text_at_end"] is False and middle["field_before"] is None

    long = "x" * CLIENT_TEXT_LIMIT
    capped = typing_evidence("hi", long)
    assert capped["capped"] is True and capped["text_at_end"] is False


# -- the command ---------------------------------------------------------------


def test_the_cli_previews_without_sending_or_writing(tmp_path: Path, capsys: Any) -> None:
    path = tmp_path / "journal.jsonl"
    book = Journal(path, clock=lambda: 1.0)
    typed(book, "hello")
    before = path.read_text(encoding="utf-8")
    from drishti.cli import build_parser

    args = build_parser().parse_args(["undo", "--dry-run", "--runs-dir", str(tmp_path)])
    assert args.func(args) == 0
    printed = capsys.readouterr().out
    assert "preview only" in printed
    assert "5 backspaces" in printed
    assert path.read_text(encoding="utf-8") == before


def test_the_cli_refuses_a_journal_that_does_not_follow(tmp_path: Path, capsys: Any) -> None:
    path = tmp_path / "journal.jsonl"
    book = Journal(path, clock=lambda: 1.0)
    typed(book, "hello")
    rows = path.read_text(encoding="utf-8").splitlines()
    rows[0] = rows[0].replace('"hello"', '"goodbye"')
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    from drishti.cli import build_parser

    args = build_parser().parse_args(["undo", "--runs-dir", str(tmp_path)])
    assert args.func(args) == 2
    assert "does not follow at line 1" in capsys.readouterr().out


def test_the_cli_says_there_is_nothing_to_take_back_in_an_empty_journal(tmp_path: Path, capsys: Any) -> None:
    book = Journal(tmp_path / "journal.jsonl", clock=lambda: 1.0)
    book.record('done "nothing to do"', sent=True, action={"verb": "done"})
    from drishti.cli import build_parser

    args = build_parser().parse_args(["undo", "--runs-dir", str(tmp_path)])
    assert args.func(args) == 1
    assert "holds no action yet" in capsys.readouterr().out


# -- the engine a packaged build runs writes it too ---------------------------


def sink_session(tmp_path: Path, **kwargs: Any) -> Any:
    """The fake session the sink tests use, with somewhere to keep a journal."""
    from tests.test_sink_ours import FakeSession

    session = FakeSession(**kwargs)
    session.cfg = SimpleNamespace(runs_dir=str(tmp_path))
    return session


def test_the_vendored_engines_sink_writes_the_line_and_undo_takes_it_back(tmp_path: Path, monkeypatch: Any) -> None:
    """A packaged build always runs the vendored loop, so the sink is the only writer."""
    from drishti.engine.commands import Command
    from drishti.engine.sink import ClientSink
    from tests.test_sink_ours import frame

    monkeypatch.setenv("DRISHTI_ENGINE", "vendored")
    session = sink_session(tmp_path, reply={"ok": True, "at": 5.0, "observed": {"text": "hello"}})
    sink = ClientSink(session)
    assert sink.journal is not None
    result = asyncio.run(sink.execute(Command(verb="type", args={"text": "hello"}, raw='type "hello"'), frame()))
    assert result.error is None

    path = tmp_path / "journal.jsonl"
    rows = records(path)
    assert rows[0]["action"]["verb"] == "type"
    assert rows[0]["action"]["typed_chars"] == 5
    assert rows[0]["action"]["field_after"] == "hello"
    assert rows[0]["sent"] is True
    assert Journal(path).verify() is None

    desk = Desk("hello")
    taken = Undoer(Journal(path), desk.send, desk.read).undo()
    assert taken[0].verified is True and desk.text == ""


def test_our_engine_does_not_write_the_same_line_twice(tmp_path: Path, monkeypatch: Any) -> None:
    """Our own loop writes the journal, with the frames; the sink stays out of it."""
    from drishti.engine.sink import ClientSink

    monkeypatch.delenv("DRISHTI_ENGINE", raising=False)  # the default engine is ours
    sink = ClientSink(sink_session(tmp_path))
    assert sink.journal is None
    assert not (tmp_path / "journal.jsonl").exists()


def test_a_dry_run_is_written_down_as_planned(tmp_path: Path, monkeypatch: Any) -> None:
    """It used to write nothing at all, which left a scripted run with no record.

    Nothing scripted is presented as live, and nothing scripted is silently dropped
    either: the line is in the journal with `planned` on it and `sent` false.
    """
    from drishti.engine.commands import Command
    from drishti.engine.sink import ClientSink
    from tests.test_sink_ours import frame

    monkeypatch.setenv("DRISHTI_ENGINE", "vendored")
    session = sink_session(tmp_path, mode="dry-run")
    sink = ClientSink(session)
    asyncio.run(sink.execute(Command(verb="type", args={"text": "hello"}, raw='type "hello"'), frame()))
    rows = list(records(tmp_path / "journal.jsonl"))
    assert len(rows) == 1
    assert rows[0]["planned"] is True and rows[0]["sent"] is False
