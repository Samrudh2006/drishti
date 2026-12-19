"""Work memory: what this machine has done, kept so the second attempt starts from it.

The two things these tests are built around are the two ways this feature could do harm:
a memory that keeps what was typed, and a memory that repeats the wrong control. The
first is checked by looking for the characters in the file; the second by asking for a
repeat of a screen that has changed.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from drishti import workmemory as wm


def store(tmp_path: Path, at: float = 1000.0) -> wm.Memory:
    return wm.Memory.in_data_dir(tmp_path, clock=lambda: at)


def a_run(**kwargs: Any) -> wm.Run:
    base: dict[str, Any] = {
        "asked": "save the note in notepad",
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


def table(*rows: dict[str, Any]) -> Any:
    """An element table in the shape `ladder.rows_of` reads, numbered from 1."""
    elements = {}
    for number, row in enumerate(rows, 1):
        elements[number] = {"role": "AXButton", "x": 0, "y": 0, "w": 40, "h": 20, **row}
    return SimpleNamespace(elements=elements)


SAVE = {"role": "AXButton", "title": "Save"}
SAVE_CHANGES = {"role": "AXButton", "title": "Save changes"}


# -- the record survives a restart -----------------------------------------
def test_a_finished_run_is_read_back_by_a_new_store(tmp_path: Path) -> None:
    store(tmp_path).record(a_run())
    read = wm.Memory.in_data_dir(tmp_path).runs()
    assert len(read) == 1
    assert read[0].asked == "save the note in notepad"
    assert read[0].app == "Notepad"
    assert [step.action for step in read[0].steps] == [wm.OPEN, wm.PRESS_CONTROL]
    assert read[0].steps[1].label == "Save"


def test_a_broken_line_is_skipped_and_the_rest_is_kept(tmp_path: Path) -> None:
    memory = store(tmp_path)
    memory.record(a_run())
    with memory.path.open("a", encoding="utf-8") as handle:
        handle.write("{not json\n")
    memory.record(a_run(asked="open notepad", at=1001.0))
    assert [run.asked for run in memory.runs()] == ["open notepad", "save the note in notepad"]


def test_the_file_and_its_folder_are_private(tmp_path: Path) -> None:
    memory = store(tmp_path)
    memory.record(a_run())
    if os.name != "nt":
        assert stat.S_IMODE(memory.path.parent.stat().st_mode) == 0o700
        assert stat.S_IMODE(memory.path.stat().st_mode) == 0o600


# -- the retention rule, as it is stated ------------------------------------
def test_the_oldest_goes_when_the_cap_is_reached(tmp_path: Path) -> None:
    memory = store(tmp_path, at=10_000_000.0)
    for index in range(wm.MAX_RECORDS + 1):
        memory.record(a_run(asked=f"task {index}", at=10_000_000.0 - (wm.MAX_RECORDS - index) * 60))
    runs = memory.runs()
    assert len(runs) == wm.MAX_RECORDS
    assert runs[-1].asked == "task 1", "the oldest record should have been trimmed"
    assert runs[0].asked == f"task {wm.MAX_RECORDS}"


def test_an_old_record_goes_once_it_is_older_than_the_window_and_not_in_the_newest_ten(tmp_path: Path) -> None:
    now = 100_000_000.0
    memory = store(tmp_path, at=now)
    for index in range(11):
        memory.record(a_run(asked=f"old {index}", at=now - wm.MAX_AGE_S - 60 + index))
    memory.record(a_run(asked="recent", at=now))
    runs = memory.runs()
    assert len(runs) == wm.KEEP_NEWEST
    assert runs[0].asked == "recent"
    assert [run.asked for run in runs].count("old 0") == 0, "the oldest record should have been trimmed"


def test_a_lone_old_record_is_kept_because_it_is_among_the_newest_ten(tmp_path: Path) -> None:
    now = 100_000_000.0
    memory = store(tmp_path, at=now)
    memory.record(a_run(asked="ancient", at=now - wm.MAX_AGE_S - 60))
    assert [run.asked for run in memory.runs()] == ["ancient"]


def test_the_newest_ten_are_kept_even_when_they_are_older_than_the_window(tmp_path: Path) -> None:
    memory = store(tmp_path, at=100_000_000.0)
    long_ago = 100_000_000.0 - wm.MAX_AGE_S - 60
    for index in range(wm.KEEP_NEWEST):
        memory.record(a_run(asked=f"old {index}", at=long_ago + index))
    assert len(memory.runs()) == wm.KEEP_NEWEST, "a machine used twice a month still remembers the last thing it did"


# -- what is never kept -----------------------------------------------------
def test_what_was_typed_is_never_in_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-not-a-real-key-0000000000")
    memory = store(tmp_path)
    decision = SimpleNamespace(verb="type", text="hunter2 and sk-not-a-real-key-0000000000", keys=(), key="")
    step = wm.step_from(decision, {"role": "AXTextField", "title": "Password"})
    memory.record(a_run(steps=[step]))
    written = memory.path.read_text(encoding="utf-8")
    assert "hunter2" not in written
    assert "sk-not-a-real-key" not in written
    assert json.loads(written.splitlines()[0])["steps"][0] == {
        "action": "type_control",
        "role": "AXTextField",
        "label": "Password",
        "chars": len("hunter2 and sk-not-a-real-key-0000000000"),
    }


def test_a_record_that_carries_typed_characters_is_refused_on_read(tmp_path: Path) -> None:
    memory = store(tmp_path)
    memory.path.write_text(
        json.dumps(
            {
                "v": 1,
                "id": "w-1",
                "at": 1.0,
                "asked": "type the password",
                "app": "Notepad",
                "result": "done",
                "steps": [{"action": "type_control", "role": "AXTextField", "label": "Password", "text": "hunter2"}],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    assert memory.runs() == [], "a file carrying what was typed must not load as a record"


def test_a_chord_is_navigation_and_a_string_of_keystrokes_is_content() -> None:
    chord = wm.step_from(SimpleNamespace(verb="press", keys=("control", "s"), key="", text=""), None)
    assert chord == {"action": "press", "keys": "control+s"}
    typed = wm.step_from(SimpleNamespace(verb="press", keys=(), key="the quick brown fox", text=""), None)
    assert typed == {"action": "plan"}


def test_a_coordinate_click_is_a_place_and_is_recorded_as_one() -> None:
    step = wm.step_from(SimpleNamespace(verb="click", x=640, y=360, keys=(), key="", text=""), None)
    assert step == {"action": "plan"}


def test_typing_into_a_control_records_the_control_and_the_length() -> None:
    step = wm.step_from(
        SimpleNamespace(verb="type", text="hello", keys=(), key=""), {"role": "AXTextField", "title": "Search"}
    )
    assert step == {"action": "type_control", "role": "AXTextField", "label": "Search", "chars": 5}


# -- recall -----------------------------------------------------------------
def test_the_newest_run_in_the_app_in_front_is_the_one_repeated(tmp_path: Path) -> None:
    memory = store(tmp_path)
    memory.record(a_run(asked="older in notepad", at=1000.0))
    memory.record(a_run(asked="in excel", app="Excel", at=1001.0))
    memory.record(a_run(asked="newer in notepad", at=1002.0))
    found = memory.newest(app="Notepad")
    assert found is not None and found.asked == "newer in notepad"


def test_with_no_run_in_this_app_the_newest_overall_is_the_answer(tmp_path: Path) -> None:
    memory = store(tmp_path)
    memory.record(a_run(asked="in excel", app="Excel", at=1001.0))
    found = memory.choose("Notepad")
    assert found is not None and found.asked == "in excel"


def test_a_stopped_run_is_never_the_one_repeated(tmp_path: Path) -> None:
    memory = store(tmp_path)
    memory.record(a_run(asked="done one", at=1000.0))
    memory.record(a_run(asked="stopped one", result=wm.STOPPED, detail="interrupted (user input)", at=1001.0))
    found = memory.newest(app="Notepad")
    assert found is not None and found.asked == "done one"


def test_where_a_control_was_found_is_answered_from_the_record(tmp_path: Path) -> None:
    memory = store(tmp_path)
    memory.record(a_run())
    found = memory.where("Save")
    assert len(found) == 1
    assert "Notepad" in found[0].sentence()
    assert "Save" in found[0].sentence()
    assert "Untitled - Notepad" in found[0].sentence()


def test_a_control_the_record_never_held_is_not_answered_with_the_nearest_one(tmp_path: Path) -> None:
    memory = store(tmp_path)
    memory.record(a_run())
    assert memory.where("Export") == []


def test_find_matches_the_request_and_the_controls(tmp_path: Path) -> None:
    memory = store(tmp_path)
    memory.record(a_run())
    memory.record(a_run(asked="open the calculator", app="Calculator", steps=[{"action": "open", "target": "calc"}], at=1001.0))
    assert [run.asked for run in memory.find("save")] == ["save the note in notepad"]
    assert [run.asked for run in memory.find("calculator")] == ["open the calculator"]
    assert memory.find("printer") == []


# -- forgetting, loudly -----------------------------------------------------
def test_forget_says_how_many_went_and_from_which_app(tmp_path: Path) -> None:
    memory = store(tmp_path)
    memory.record(a_run())
    memory.record(a_run(asked="open excel", app="Excel", at=1001.0))
    report = memory.forget("Notepad")
    assert report.count == 1 and report.apps == ("Notepad",)
    assert "forgot 1 record" in report.sentence()
    assert [run.app for run in memory.runs()] == ["Excel"]


def test_forget_all_takes_everything_and_says_so(tmp_path: Path) -> None:
    memory = store(tmp_path)
    memory.record(a_run())
    memory.record(a_run(asked="open excel", app="Excel", at=1001.0))
    report = memory.forget("all")
    assert report.count == 2
    assert memory.runs() == []


def test_forget_with_nothing_to_forget_says_that_rather_than_nothing(tmp_path: Path) -> None:
    report = store(tmp_path).forget("Notepad")
    assert report.count == 0
    assert "nothing was forgotten" in report.sentence()


# -- corrections ------------------------------------------------------------
def test_a_stopped_run_becomes_the_correction_the_next_task_reads(tmp_path: Path) -> None:
    memory = store(tmp_path)
    memory.record(a_run(result=wm.STOPPED, detail="interrupted (user input)"))
    line = memory.correction_line("Notepad")
    assert "stopped this at step 2" in line
    assert "Save" in line


def test_the_persons_own_correction_is_what_the_next_task_reads(tmp_path: Path) -> None:
    memory = store(tmp_path)
    run = a_run()
    memory.record(run)
    assert memory.correct(run.id, "the save button is in the File menu, not the toolbar") is not None
    line = memory.correction_line("Notepad")
    assert "the save button is in the File menu" in line


def test_an_app_with_no_correction_adds_no_line(tmp_path: Path) -> None:
    memory = store(tmp_path)
    memory.record(a_run())
    assert memory.correction_line("Notepad") == ""
    assert memory.correction_line("Excel") == ""


# -- repeating, and refusing to --------------------------------------------
def test_a_recorded_run_becomes_the_lines_it_ran(tmp_path: Path) -> None:
    run = a_run()
    got = wm.plan(run, table(SAVE), front_app="Notepad")
    assert got.ok
    assert got.lines == ('open "notepad"', "click #1")


def test_a_control_that_moved_is_recovered_by_name() -> None:
    run = a_run()
    got = wm.plan(run, table(SAVE_CHANGES), front_app="Notepad")
    assert got.ok and got.lines[-1] == "click #1"


def test_a_control_that_is_gone_refuses_at_that_step() -> None:
    got = wm.plan(a_run(), table({"role": "AXButton", "title": "Cancel"}), front_app="Notepad")
    assert not got.ok
    assert got.refused_at == 2
    assert "no control named" in got.reason


def test_two_controls_with_the_name_are_a_question_not_a_pick() -> None:
    got = wm.plan(a_run(), table(SAVE, SAVE), front_app="Notepad")
    assert not got.ok
    assert got.refused_at == 2


def test_another_app_in_front_refuses_instead_of_repeating_there() -> None:
    run = a_run(steps=[{"action": "press_control", "role": "AXButton", "label": "Save"}])
    got = wm.plan(run, table(SAVE), front_app="Excel")
    assert not got.ok
    assert "Excel" in got.reason and "Notepad" in got.reason


def test_a_run_that_opens_its_app_may_start_from_another_window() -> None:
    run = a_run()
    assert run.opens_its_app
    assert wm.plan(run, table(SAVE), front_app="Excel").ok


def test_a_run_with_a_coordinate_step_is_not_repeatable_and_says_which_step() -> None:
    run = a_run(steps=[{"action": "open", "target": "notepad"}, {"action": "plan"}])
    got = wm.plan(run, table(SAVE), front_app="Notepad")
    assert not got.ok
    assert "step 2" in got.reason
    assert got.lines == ()


def test_a_run_that_typed_is_repeatable_and_the_words_are_a_gap() -> None:
    run = a_run(
        steps=[
            {"action": "open", "target": "notepad"},
            {"action": "type_control", "role": "AXTextField", "label": "Search", "chars": 5},
            {"action": "press_control", "role": "AXButton", "label": "Save"},
        ]
    )
    assert run.replayable, "a run that typed is the archetypal task to repeat"
    got = wm.plan(run, table({"role": "AXTextField", "title": "Search"}, SAVE), front_app="Notepad")
    assert got.ok
    assert not got.ready, "the words are not stored, so the plan is not runnable until they are given"
    assert [gap.label for gap in got.gaps] == ["Search"]
    assert got.gaps[0].index == 2
    assert "what should it say" in got.gaps[0].prompt()
    assert got.fill({2: "receipts"}) == ('open "notepad"', 'type #1 "receipts"', "click #2")


def test_the_gap_sits_where_the_typing_was_not_at_the_end() -> None:
    run = a_run(
        steps=[
            {"action": "type_control", "role": "AXTextField", "label": "Search", "chars": 1},
            {"action": "press_control", "role": "AXButton", "label": "Save"},
        ]
    )
    got = wm.plan(run, table({"role": "AXTextField", "title": "Search"}, SAVE), front_app="Notepad")
    assert got.fill({1: "x"}) == ('type #1 "x"', "click #2")


def test_no_table_is_a_refusal_and_not_a_fresh_plan() -> None:
    got = wm.plan(a_run(), SimpleNamespace(elements={}), front_app="Notepad")
    assert not got.ok
    assert got.lines == ()


def test_a_run_with_no_app_is_not_repeatable() -> None:
    run = a_run(app="")
    assert not run.replayable
    assert "which app" in run.why_not_replayable()


def test_a_window_that_publishes_no_names_says_so_instead_of_not_on_screen() -> None:
    """The control is not missing; the window has no words for it.

    Every Tk 8.6 widget is in the element table with a correct box and no name, so a
    recorded "press Save" cannot match, and "no control named Save is on this screen"
    tells the person something untrue about their own window.
    """
    got = wm.plan(a_run(), table({"role": "AXButton", "title": ""}), front_app="Notepad")
    assert not got.ok
    assert "none of them has a name" in got.reason, got.reason
    assert "no control named" not in got.reason, got.reason
