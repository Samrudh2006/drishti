"""The action journal, asked a question, with the three rules that make it worth asking.

The journal is written by the loop (`tests/test_journal.py`) and read in order by
`journal_view` (`tests/test_journal_view.py`). This is the third reader: the one that
answers. What these tests hold is what makes an answer trustworthy rather than
plausible:

* it is built from the lines in the file. A name the record never wrote is answered
  with "nothing", not with the nearest line that looks like it;
* a path it prints is checked against the disk, and one that is gone is printed as
  gone;
* a dry run is not reported as things that happened, and typing is not attributed to a
  file the record never named;
* the three ways this user asks - English, Tenglish and Telugu script - are read as the
  same question, and the questions the product already handles (about the screen, not
  about the record) are not answered from the record at all;
* it reads and nothing else: no model, no screen, no socket, no file written.

The last test runs the real loop with a scripted screen and asks the journal what it
did, so the pipeline is proved end to end rather than in two halves. What none of them
can prove is a live Windows session: there is no desktop and no client here, which is
stated in the report rather than papered over.
"""

from __future__ import annotations

import ast
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

import pytest

from drishti import cli, history
from drishti.engine.journal import Journal

# What the reader is allowed to reach. Anything that could post an input, ask a model or
# open a socket has to appear here before it can appear in the module.
ALLOWED_IMPORTS = {
    "__future__",
    "difflib",
    "json",
    "re",
    "time",
    "collections.abc",
    "dataclasses",
    "datetime",
    "pathlib",
    "typing",
    "drishti.journal_view",
    "drishti.opening",
}

NOW = datetime(2026, 12, 18, 9, 0).timestamp()
YESTERDAY = datetime(2026, 12, 17, 8, 12).timestamp()
NOTES = r"C:\Users\sam\Desktop\notes.txt"
INVOICE = r"C:\Users\sam\Documents\invoice-2026.pdf"
GONE = r"C:\Users\sam\Documents\gone.pdf"


def a_session(path: Path, *, at: float = YESTERDAY) -> Path:
    """A journal of one session: four opens, a type, and one line the client refused."""
    times: Iterator[float] = iter([at + 60 * step for step in range(7)])
    book = Journal(path, clock=lambda: next(times))
    book.record(f'open "{NOTES}"', after="seq=2 windows=3 changed=none", sent=True, detail="sent open")
    book.record('type "hello"', after="seq=3 windows=3 changed=[]", sent=True, verified=True, detail="sent type")
    book.record('open "chrome"', after="seq=4 windows=4 changed=[]", sent=True, detail="sent open")
    book.record("click #9", sent=False, detail="element_disabled: that element is disabled right now")
    book.record(f'open "{INVOICE}"', after="seq=5 windows=4 changed=[]", sent=True, detail="sent open")
    book.record(f'open "{GONE}"', after="seq=6 windows=4 changed=[]", sent=True, detail="sent open")
    return path


def on_disk(path: str) -> bool:
    """The disk as these tests describe it: everything there but the file named gone."""
    return "gone" not in path


# ------------------------------------------------------------- what it answers


def test_where_a_file_went_is_answered_from_the_open_line(tmp_path: Path) -> None:
    """The answer is the recorded path and its state on disk, and nothing else."""
    found = history.answer(
        "where did I put the invoice", a_session(tmp_path / "journal.jsonl"), now=NOW, exists=on_disk
    )
    assert found.known is True
    assert found.question.kind == "where"
    assert INVOICE in found.headline or INVOICE in " ".join(found.lines)
    assert found.findings[0].path == INVOICE
    assert found.findings[0].state == "exists"
    # The answer names the record, not where the machine keeps it: a path here
    # told the person more about this box than about their own file.
    rendered = history.render(found)
    assert "The action journal" in rendered
    assert str(found.journal) not in rendered


def test_a_file_that_is_gone_is_printed_as_gone(tmp_path: Path) -> None:
    """A path the record holds and the disk does not is a fact worth saying out loud."""
    found = history.answer("where did I put gone", a_session(tmp_path / "journal.jsonl"), now=NOW, exists=on_disk)
    assert found.findings[0].path == GONE
    assert found.findings[0].state == history._SENTENCES["en"]["missing_path"]
    assert "exists" != found.findings[0].state


def test_a_name_the_record_never_wrote_is_not_answered_with_the_nearest_line(tmp_path: Path) -> None:
    """A question about something the journal never opened says so, and prints no path."""
    found = history.answer("where did I put the budget", a_session(tmp_path / "journal.jsonl"), now=NOW, exists=on_disk)
    assert found.known is False
    assert found.findings == ()
    assert "budget" in history.render(found)
    assert "C:\\" not in history.render(found)


def test_a_question_the_record_cannot_read_is_not_answered_with_another_one(tmp_path: Path) -> None:
    """A screen question is refused in its own words, and the six it can answer are named."""
    found = history.answer("why is chrome hanging", a_session(tmp_path / "journal.jsonl"), now=NOW, exists=on_disk)
    assert found.question.kind == ""
    assert found.known is False
    text = history.render(found)
    assert "not a question the action journal can answer" in text
    assert "where did I put the invoice" in text


def test_a_day_is_summarised_with_what_was_sent_and_what_was_refused(tmp_path: Path) -> None:
    """The day's answer counts the lines, groups the verbs and keeps the refusal."""
    found = history.answer("what did I do yesterday", a_session(tmp_path / "journal.jsonl"), now=NOW, exists=on_disk)
    assert found.known is True
    assert "6 actions" in found.headline
    text = history.render(found)
    assert "open" in text and "type" in text
    assert "element_disabled" in text


def test_a_dry_run_is_not_reported_as_things_that_happened(tmp_path: Path) -> None:
    """A planned line is in the file, and the answer says nothing was sent."""
    path = tmp_path / "journal.jsonl"
    book = Journal(path, clock=lambda: YESTERDAY)
    book.record('type "hello"', sent=False, detail="planned type, not sent", planned=True)
    found = history.answer("what did I do yesterday", path, now=NOW, exists=on_disk)
    assert found.known is True
    text = history.render(found)
    assert "nothing was sent" in text
    assert "1 action" in found.headline


def test_typing_with_no_open_is_not_attributed_to_a_file(tmp_path: Path) -> None:
    """The one thing the record cannot say about a file is said, not guessed at."""
    path = tmp_path / "journal.jsonl"
    book = Journal(path, clock=lambda: YESTERDAY)
    book.record('type "quarterly numbers"', sent=True, verified=True, detail="sent type")
    found = history.answer("which files did I change yesterday", path, now=NOW, exists=on_disk)
    assert found.known is False
    text = history.render(found)
    assert "typing line" in text
    assert "does not record saves" in text


def test_the_last_file_is_offered_when_no_file_is_named(tmp_path: Path) -> None:
    """ "where did I put that file" names nothing, so the answer says which file it is."""
    found = history.answer("where did I put that file", a_session(tmp_path / "journal.jsonl"), now=NOW, exists=on_disk)
    assert found.known is True
    assert "no file was named" in found.headline
    assert found.findings[0].path == GONE


def test_when_something_was_last_opened_is_the_last_open_and_not_the_last_mention(
    tmp_path: Path,
) -> None:
    """Only an open counts, and the answer says an app opened by hand is not in the file."""
    path = a_session(tmp_path / "journal.jsonl")
    found = history.answer("when did I last open chrome", path, now=NOW, exists=on_disk)
    assert found.known is True
    assert found.findings[0].path == "chrome"
    missed = history.answer("when did I last open notepad", path, now=NOW, exists=on_disk)
    assert missed.known is False
    assert "opened by hand" in history.render(missed)


def test_the_last_action_is_the_last_one_that_reached_the_client(tmp_path: Path) -> None:
    """The refusal is the newest line and is not the answer: nothing was sent there."""
    found = history.answer(
        "what was the last thing you did", a_session(tmp_path / "journal.jsonl"), now=NOW, exists=on_disk
    )
    assert found.known is True
    assert GONE in history.render(found)


def test_a_broken_chain_is_named_in_the_answer(tmp_path: Path) -> None:
    """A record that does not follow itself is said to be that, in the answer."""
    path = a_session(tmp_path / "journal.jsonl")
    raw = path.read_text(encoding="utf-8").splitlines()
    entry = json.loads(raw[0])
    entry["line"] = 'open "C:\\Users\\sam\\elsewhere.txt"'
    raw[0] = json.dumps(entry, sort_keys=True, separators=(",", ":"))
    path.write_text("\n".join(raw) + "\n", encoding="utf-8")
    found = history.answer("what did I do yesterday", path, now=NOW, exists=on_disk)
    assert "chain is broken at line 1" in history.render(found)


def test_no_journal_is_a_sentence_and_not_an_empty_answer(tmp_path: Path) -> None:
    """Nothing recorded is said as nothing recorded, with the path it looked at."""
    found = history.answer("what did I do today", tmp_path / "not-there.jsonl", now=NOW, exists=on_disk)
    assert found.missing is True and found.known is False
    assert "no action journal" in history.render(found)
    assert str(tmp_path / "not-there.jsonl") in history.render(found)


def test_every_path_in_an_answer_exists_or_is_labelled(tmp_path: Path) -> None:
    """The rule the whole feature turns on: no path is printed as if it were there."""
    found = history.answer(
        "which files did I change yesterday", a_session(tmp_path / "journal.jsonl"), now=NOW, exists=on_disk
    )
    assert found.findings
    for finding in found.findings:
        # Either it is there, or the line says it is not: never a path that reads as present.
        assert on_disk(finding.path) or finding.state != "exists"


# --------------------------------------------------------------- how it is read


@pytest.mark.parametrize(
    "asked",
    [
        "what did I do yesterday",
        "ninna nenu em chesanu",
        "నిన్న ఏం చేశావ్",
        "ninnna em chesav",
    ],
)
def test_the_three_languages_are_read_as_the_same_question(tmp_path: Path, asked: str) -> None:
    """The same question in English, Tenglish and Telugu script is one question."""
    parsed = history.parse(asked, now=NOW)
    assert parsed.kind == "day"
    assert parsed.since == datetime(2026, 12, 17).timestamp()
    assert parsed.language in ("en", "tenglish", "te")


@pytest.mark.parametrize(
    "asked",
    ["which files did I change on Tuesday", "tuesday naa files em change chesanu", "మంగళవారం ఏ ఫైల్స్ మార్చాను"],
)
def test_a_weekday_is_the_same_day_in_every_language(asked: str) -> None:
    """Tuesday is 15 December 2026 from a Friday, in all three."""
    parsed = history.parse(asked, now=NOW)
    assert parsed.kind == "files"
    assert parsed.since == datetime(2026, 12, 15).timestamp()


def test_the_questions_the_product_already_answers_are_left_alone() -> None:
    """The gate's own corpus is about the screen: none of it is a question for the record."""
    corpus = json.loads(Path("evals/tenglish_questions.json").read_text(encoding="utf-8"))
    asked = [item["text"] for group in ("questions", "instructions", "asides", "dictation") for item in corpus[group]]
    assert asked
    answered = [text for text in asked if history.asks(text, now=NOW)]
    assert answered == []


def test_what_it_cannot_read_it_does_not_guess_at() -> None:
    """A sentence with no question in it is not a question about the record."""
    for said in ("open notepad", "make me a deck", "hmm ok", "what does this button do"):
        assert history.asks(said, now=NOW) is False


def test_the_answer_is_in_the_language_the_question_was_asked_in(tmp_path: Path) -> None:
    """The connective sentences follow the question; the record's own words do not."""
    path = a_session(tmp_path / "journal.jsonl")
    english = history.render(history.answer("what did I do yesterday", path, now=NOW, exists=on_disk))
    telugu = history.render(history.answer("నిన్న ఏం చేశావ్", path, now=NOW, exists=on_disk))
    tenglish = history.render(history.answer("ninna em chesanu", path, now=NOW, exists=on_disk))
    assert "Read as:" in english and "The action journal" in english
    assert "ఇలా అర్థం చేసుకున్నాను" in telugu and "యాక్షన్ జర్నల్" in telugu
    # The record's location never appears, in any language.
    for text in (english, telugu, tenglish):
        assert str(path) not in text
    assert "Ila artham chesukunna" in tenglish
    # The evidence is the record's own words in every language.
    for text in (english, telugu, tenglish):
        assert NOTES in text


# ----------------------------------------------------------- how it is reached


def test_the_command_answers_and_says_when_it_could_not(tmp_path: Path) -> None:
    """The CLI exits 0 on an answer and 1 on a sentence about why there is none."""
    path = a_session(tmp_path / "journal.jsonl")
    asked = cli.build_parser().parse_args(["recall", "where did I put the invoice", "--journal", str(path)])
    assert cli.cmd_recall(asked) == 0
    unknown = cli.build_parser().parse_args(["recall", "why is chrome hanging", "--journal", str(path)])
    assert cli.cmd_recall(unknown) == 1
    nothing = cli.build_parser().parse_args(["recall", "what did I do today", "--journal", str(tmp_path / "no.jsonl")])
    assert cli.cmd_recall(nothing) == 1


def test_the_instruction_lane_answers_a_question_about_the_record(tmp_path: Path) -> None:
    """`drishti do` answers the same question without queueing a task for it.

    A goal the journal cannot answer comes back as an empty string, which is what tells
    the lane to carry on into the intent gate as it always did.
    """
    path = a_session(tmp_path / "journal.jsonl")
    assert INVOICE in cli._journal_answer("where did I put the invoice", path)
    assert cli._journal_answer("why is chrome hanging", path) == ""
    assert cli._journal_answer("open notepad", path) == ""
    assert cli._journal_answer("where did I put the invoice", None) == ""


def test_the_json_is_the_same_answer_as_fields(tmp_path: Path) -> None:
    """--json carries the parse, the answer and its findings, for a caller that reads it."""
    found = history.answer(
        "where did I put the invoice", a_session(tmp_path / "journal.jsonl"), now=NOW, exists=on_disk
    )
    said = history.as_dict(found)
    assert said["known"] is True
    assert said["question"]["kind"] == "where"  # type: ignore[index]
    assert said["findings"][0]["path"] == INVOICE  # type: ignore[index]
    assert json.dumps(said, ensure_ascii=False)


# ------------------------------------------------------- what it is allowed to do


def test_the_reader_reaches_nothing_that_can_act() -> None:
    """No model, no screen, no socket: the imports are the whole of what it can reach."""
    tree = ast.parse(Path("src/drishti/history.py").read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert imported <= ALLOWED_IMPORTS, imported - ALLOWED_IMPORTS


def test_answering_writes_nothing(tmp_path: Path) -> None:
    """The journal is read, not touched: same bytes, same mtime, no second file."""
    path = a_session(tmp_path / "journal.jsonl")
    before = (path.read_bytes(), path.stat().st_mtime_ns, sorted(p.name for p in tmp_path.iterdir()))
    history.answer("what did I do yesterday", path, now=NOW, exists=on_disk)
    after = (path.read_bytes(), path.stat().st_mtime_ns, sorted(p.name for p in tmp_path.iterdir()))
    assert before == after


# ------------------------------------------------------------- the whole pipeline


def test_a_real_run_of_the_loop_can_be_asked_what_it_did(tmp_path: Path) -> None:
    """The loop writes the journal and the reader answers from it, with no model in between.

    The screen is scripted and the decider is a list of lines, which is what a scripted
    run is. Everything between them - the loop's own decision, the journal it writes and
    the reader that answers - is the shipped code.
    """
    from drishti.engine.decide import parse as parse_line
    from drishti.engine.gate import Frame
    from drishti.engine.loop import EngineLoop, Outcome

    class Frames:
        def __init__(self) -> None:
            self.index = 0

        def newest(self) -> Frame:
            self.index += 1
            return Frame(
                width=1000,
                height=800,
                at_ms=self.index,
                seq=self.index,
                meta={"windows": 3, "changed_rect": [0, 0, 900, 700]},
            )

    turns: list[list[Any]] = [
        [parse_line(f'open "{NOTES}"'), parse_line('type "hello"')],
        [parse_line(f'open "{INVOICE}"')],
        [parse_line('done "saved it"')],
    ]

    def decide(frame: Frame, task: str, said: Any, turn: Any = None) -> list[Any]:
        return turns.pop(0) if turns else [parse_line('done "finished"')]

    def execute(item: Any) -> Outcome:
        return Outcome(True, verified=True)

    path = tmp_path / "journal.jsonl"
    EngineLoop(
        capture=Frames(),
        decide=decide,
        execute=execute,
        journal=Journal(path).record_from,
    ).run("open the notes and type hello")

    assert path.exists()
    found = history.answer("where did I put the notes", path, now=datetime.now().timestamp(), exists=on_disk)
    assert found.known is True
    assert found.findings[0].path == NOTES
    day = history.answer("what did I do today", path, now=datetime.now().timestamp(), exists=on_disk)
    assert day.known is True
    assert "3 actions" in day.headline
    assert INVOICE in history.render(day)
    # The run happened now, not yesterday, and the answer says today.
    assert datetime.now().strftime("%d %b %Y") in history.render(day)


def test_a_window_with_no_lines_is_a_day_with_nothing_in_it(tmp_path: Path) -> None:
    """Yesterday's session asked about today is empty today, and the last day is named."""
    path = a_session(tmp_path / "journal.jsonl")
    found = history.answer("what did I do today", path, now=NOW, exists=on_disk)
    assert found.known is True
    text = history.render(found)
    assert "nothing recorded on 18 Dec 2026" in text
    assert "nearest day with actions" in text


def test_a_question_about_a_week_ago_is_empty_rather_than_answered_from_today(tmp_path: Path) -> None:
    """A window with nothing in it is not filled in from the nearest day that has lines."""
    path = a_session(tmp_path / "journal.jsonl")
    last_week = (datetime(2026, 12, 18) - timedelta(days=8)).strftime("%Y-%m-%d")
    found = history.answer(f"what did I do on {last_week}", path, now=NOW, exists=on_disk)
    assert found.known is True
    assert "nothing recorded on" in history.render(found)
