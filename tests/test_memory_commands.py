"""The commands a person uses to look at the memory, and what they say when it is empty.

Every test drives the real parser and the real command body with a config pointed at a
temporary folder, and asserts on what was printed. The store is filled by the module
itself rather than by hand-written JSON, so a change to the record's shape shows up here
as a failing command rather than as a silent mismatch.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from drishti import cli
from drishti import workmemory as wm
from drishti.config import Config


def args_for(argv: list[str]) -> argparse.Namespace:
    return cli.build_parser().parse_args(argv)


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> wm.Memory:
    made = Config()
    made.data_dir = str(tmp_path / "data")
    (tmp_path / "data").mkdir(exist_ok=True)
    monkeypatch.setattr(cli, "_config_from_args", lambda args: made)
    return wm.Memory.in_data_dir(made.data_dir)


def a_run(asked: str = "save the note in notepad", **kwargs: object) -> wm.Run:
    base: dict[str, object] = {
        "asked": asked,
        "app": "Notepad",
        "window": "Untitled - Notepad",
        "result": wm.DONE,
        "steps": [
            {"action": "open", "target": "notepad"},
            {"action": "press_control", "role": "AXButton", "label": "Save"},
        ],
        "at": 1000.0,
    }
    base.update(kwargs)
    return wm.note_run(**base)


# -- the list ---------------------------------------------------------------
def test_an_empty_memory_says_so_rather_than_printing_nothing(
    store: wm.Memory, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli._cmd_memory(args_for(["memory"])) == 0
    printed = capsys.readouterr().out
    assert "nothing remembered yet" in printed
    assert str(store.path) in printed


def test_the_list_names_the_retention_rule_it_keeps(store: wm.Memory, capsys: pytest.CaptureFixture[str]) -> None:
    store.record(a_run())
    assert cli._cmd_memory(args_for(["memory"])) == 0
    printed = capsys.readouterr().out
    assert "the last 200" in printed
    assert "30 days" in printed
    assert "save the note in notepad" in printed
    assert "Notepad" in printed


def test_the_list_can_be_read_as_json(store: wm.Memory, capsys: pytest.CaptureFixture[str]) -> None:
    store.record(a_run())
    assert cli._cmd_memory(args_for(["memory", "--json"])) == 0
    body = json.loads(capsys.readouterr().out)
    assert body["summary"]["count"] == 1
    assert body["runs"][0]["asked"] == "save the note in notepad"


# -- one run ----------------------------------------------------------------
def test_show_names_the_steps_and_whether_it_can_be_repeated(
    store: wm.Memory, capsys: pytest.CaptureFixture[str]
) -> None:
    run = store.record(a_run())
    assert run is not None
    assert cli._cmd_memory(args_for(["memory", "show", run.id])) == 0
    printed = capsys.readouterr().out
    assert "open \"notepad\"" in printed
    assert 'press AXButton "Save"' in printed
    assert "repeatable: yes" in printed


def test_show_says_a_typed_run_will_ask_for_the_words(store: wm.Memory, capsys: pytest.CaptureFixture[str]) -> None:
    run = store.record(
        a_run(steps=[{"action": "type_control", "role": "AXTextField", "label": "Search", "chars": 4}])
    )
    assert run is not None
    assert cli._cmd_memory(args_for(["memory", "show", run.id])) == 0
    printed = capsys.readouterr().out
    assert "repeatable: yes" in printed
    assert "ask for the words typed into 1 step(s)" in printed


def test_show_of_an_id_that_is_not_there_says_so(store: wm.Memory, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli._cmd_memory(args_for(["memory", "show", "w-404"])) == 1
    assert "no run with id" in capsys.readouterr().out


# -- finding ----------------------------------------------------------------
def test_find_answers_with_the_run_that_carries_the_words(
    store: wm.Memory, capsys: pytest.CaptureFixture[str]
) -> None:
    store.record(a_run())
    assert cli._cmd_memory(args_for(["memory", "find", "Save"])) == 0
    assert "save the note in notepad" in capsys.readouterr().out


def test_find_of_words_the_record_never_held_answers_nothing(
    store: wm.Memory, capsys: pytest.CaptureFixture[str]
) -> None:
    store.record(a_run())
    assert cli._cmd_memory(args_for(["memory", "find", "printer"])) == 1
    assert "nothing in the record matches" in capsys.readouterr().out


# -- forgetting -------------------------------------------------------------
def test_forget_says_how_many_went_and_from_which_app(
    store: wm.Memory, capsys: pytest.CaptureFixture[str]
) -> None:
    store.record(a_run())
    assert cli._cmd_memory(args_for(["memory", "forget", "Notepad"])) == 0
    printed = capsys.readouterr().out
    assert "forgot 1 record (Notepad)" in printed
    assert store.runs() == []


def test_forget_with_nothing_there_says_nothing_was_forgotten(
    store: wm.Memory, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli._cmd_memory(args_for(["memory", "forget", "Notepad"])) == 1
    assert "nothing was forgotten" in capsys.readouterr().out


# -- correcting -------------------------------------------------------------
def test_correct_keeps_the_words_for_the_next_task(
    store: wm.Memory, capsys: pytest.CaptureFixture[str]
) -> None:
    run = store.record(a_run())
    assert run is not None
    assert cli._cmd_memory(args_for(["memory", "correct", run.id, "the save button is in the File menu"])) == 0
    printed = capsys.readouterr().out
    assert "kept it" in printed
    assert "the save button is in the File menu" in store.correction_line("Notepad")


# -- again ------------------------------------------------------------------
def test_again_refuses_in_one_sentence_and_names_the_run(
    store: wm.Memory, capsys: pytest.CaptureFixture[str]
) -> None:
    store.record(a_run())
    assert cli._cmd_again(args_for(["again"])) == 1
    printed = capsys.readouterr().out.strip()
    assert printed.count(".") == 2, "one sentence: this is an app command, here is what it repeats"
    assert "app command" in printed
    assert "save the note in notepad" in printed
    assert "only the window can drive a screen" in printed


def test_again_with_nothing_recorded_says_there_is_nothing_to_repeat(
    store: wm.Memory, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli._cmd_again(args_for(["again"])) == 1
    assert "nothing to repeat yet" in capsys.readouterr().out


def test_again_does_not_pretend_a_run_it_could_not_repeat_is_the_feature(
    store: wm.Memory, capsys: pytest.CaptureFixture[str]
) -> None:
    store.record(a_run(steps=[{"action": "plan"}]))
    assert cli._cmd_again(args_for(["again"])) == 1
    printed = capsys.readouterr().out
    assert "app command" in printed
    assert "it would run" not in printed


# -- the instruction lane ---------------------------------------------------
def test_do_answers_do_that_again_from_the_record(store: wm.Memory) -> None:
    store.record(a_run())
    answer = cli._again_answer("do that again", str(store.path.parent))
    assert answer is not None
    assert answer["ok"] is False
    assert "save the note in notepad" in answer["summary"]
    assert "app command" in answer["summary"]
    assert answer["reason"] == "an app command, not this one"


def test_do_answers_nothing_to_repeat_when_the_memory_is_empty(store: wm.Memory) -> None:
    answer = cli._again_answer("do that again", str(store.path.parent))
    assert answer is not None
    assert "nothing to repeat yet" in answer["summary"]


def test_a_normal_instruction_is_not_answered_from_the_record(store: wm.Memory) -> None:
    store.record(a_run())
    assert cli._again_answer("save the note in notepad", str(store.path.parent)) is None


def test_the_ways_it_is_said_are_matched_and_a_longer_sentence_is_not() -> None:
    for said in ("do that again", "Do that again?", "malli cheyyi", "phir se karo"):
        assert wm.again_text(said), said
    for said in ("try again when the page loads", "open notepad again", ""):
        assert not wm.again_text(said), said
