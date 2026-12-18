"""The handoff rule: what was done, what moved, and where resuming starts.

The property every test here is about is the same one: a resume never repeats a line
that already worked, and a resume on a screen that moved is a decision rather than a
replay. The screen readings are handed in, so the rules run on any machine; the reading
of a real desktop is `tests/test_live_watch_and_handoff_windows.py`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drishti.engine.handoff import (
    Checkpoint,
    Screen,
    Step,
    Store,
    continuation,
    drift,
    observe,
    resume,
)


def checkpoint(**overrides) -> Checkpoint:
    base = dict(
        task="rename the report and save it",
        at=100.0,
        reason="interrupted (user input)",
        steps=(
            Step("open report.docx", verb="open", sent=True, verified=True),
            Step('type "final"', verb="type", sent=True, verified=True),
            Step("press #2", verb="press", sent=True, verified=False),
        ),
        remaining=("click Save",),
        screen=Screen(
            at=100.0, front="report.docx - Word", windows=("report.docx - Word", "Chrome"), field="final", files=()
        ),
    )
    base.update(overrides)
    return Checkpoint(**base)


def unchanged() -> Screen:
    return Screen(
        at=400.0, front="report.docx - Word", windows=("report.docx - Word", "Chrome"), field="final", files=()
    )


# ------------------------------------------------------------------ the words
def test_continuation_recognises_what_he_actually_says() -> None:
    for request in (
        "continue",
        "Continue",
        "resume",
        "nuvvu continue chey",
        "continue chey",
        "inka chey",
        "continue from where you left",
        "carry on",
    ):
        assert continuation(request), request


def test_a_request_that_names_work_is_not_a_handoff() -> None:
    for request in ("continue the deck", "open the deck", "make me a deck", "inka aa file", "", "   "):
        assert not continuation(request), request


# ------------------------------------------------------------------ the readings
def test_drift_is_read_off_the_two_screens_and_nothing_else() -> None:
    before = checkpoint().screen
    after = Screen(
        at=200.0,
        front="Chrome",
        windows=("Chrome", "report.docx - Word", "Downloads"),
        field="final and mine",
        files=("notes.txt",),
    )
    moved = drift(before, after)
    assert moved.material
    assert moved.front_changed
    assert moved.opened == ("Downloads",)
    assert moved.field_edited
    assert moved.files_added == ("notes.txt",)
    assert moved.quiet_s == pytest.approx(100.0)
    assert any("field" in sentence for sentence in moved.sentences())


def test_the_same_screen_is_not_a_change() -> None:
    before = checkpoint().screen
    moved = drift(before, unchanged())
    assert not moved.material
    assert moved.sentences() == []


# ------------------------------------------------------------------- the resume
def test_nothing_moved_means_continue_and_the_done_lines_are_kept_out_of_it() -> None:
    plan = resume(checkpoint(remaining=("click Save", 'type "final"')), unchanged())
    assert plan.kind == "continue"
    assert plan.task == "rename the report and save it"
    assert plan.keep == ("click Save",)
    assert plan.drop == ('type "final"',)
    assert "do not repeat" in plan.note
    assert "Already done" in plan.note


def test_the_window_in_front_changing_means_decide_again_not_replay() -> None:
    after = Screen(at=200.0, front="Chrome", windows=("Chrome", "report.docx - Word"), field="final")
    plan = resume(checkpoint(), after)
    assert plan.kind == "revise"
    assert plan.keep == ()
    assert plan.drop == ("click Save",)
    assert "not being replayed" in plan.note
    assert "Chrome" in plan.note
    assert "Chrome" in plan.sentence


def test_a_field_he_edited_means_decide_again() -> None:
    after = Screen(
        at=200.0, front="report.docx - Word", windows=("report.docx - Word", "Chrome"), field="final, edited by me"
    )
    plan = resume(checkpoint(), after)
    assert plan.kind == "revise"
    assert "the field I had typed into does not read what I left in it" in plan.note


def test_a_file_that_appeared_means_decide_again() -> None:
    after = Screen(
        at=200.0,
        front="report.docx - Word",
        windows=("report.docx - Word", "Chrome"),
        field="final",
        files=("report-final.docx",),
    )
    plan = resume(checkpoint(), after)
    assert plan.kind == "revise"
    assert "report-final.docx" in plan.note


def test_a_journal_that_does_not_follow_refuses_rather_than_guessing() -> None:
    plan = resume(checkpoint(), unchanged(), journal_ok=False)
    assert plan.kind == "refuse"
    assert "will not resume on a guess" in plan.sentence
    assert plan.task == ""


def test_a_screen_nothing_could_read_refuses() -> None:
    plan = resume(checkpoint(), Screen(at=200.0))
    assert plan.kind == "refuse"
    assert "cannot see the screen" in plan.sentence


def test_nothing_to_hand_back_refuses() -> None:
    plan = resume(checkpoint(task=""), unchanged())
    assert plan.kind == "refuse"


def test_a_line_that_was_sent_and_not_verified_is_said_out_loud() -> None:
    plan = resume(checkpoint(), unchanged())
    assert "Sent but nothing confirmed" in plan.note
    assert "press #2" in plan.note


# -------------------------------------------------------------------- the store
def test_a_checkpoint_survives_the_file_it_is_written_to(tmp_path: Path) -> None:
    store = Store(tmp_path / "handoff.json")
    assert store.load() is None
    store.save(checkpoint())
    read = store.load()
    assert read is not None
    assert read.task == "rename the report and save it"
    assert [step.line for step in read.steps] == ["open report.docx", 'type "final"', "press #2"]
    assert read.screen.field == "final"
    assert read.remaining == ("click Save",)
    store.clear()
    assert store.load() is None


def test_a_file_that_does_not_parse_reads_as_nothing_to_continue(tmp_path: Path) -> None:
    path = tmp_path / "handoff.json"
    path.write_text("{not json", encoding="utf-8")
    assert Store(path).load() is None


def test_what_is_written_down_is_redacted_like_the_journal(tmp_path: Path) -> None:
    secret = "sk-" + "a" * 40
    store = Store(tmp_path / "handoff.json")
    store.save(
        checkpoint(
            task=f"paste {secret} into the box",
            screen=Screen(at=1.0, front="Chrome", windows=("Chrome",), field=secret),
        )
    )
    raw = (tmp_path / "handoff.json").read_text(encoding="utf-8")
    assert secret not in raw
    assert "[redacted]" in raw


def test_a_desk_that_raises_is_an_empty_reading_not_a_failure() -> None:
    class Broken:
        def screen(self) -> Screen:
            raise RuntimeError("no accessibility bus")

    seen = observe(Broken())
    assert seen.windows == ()
    assert seen.front == ""
