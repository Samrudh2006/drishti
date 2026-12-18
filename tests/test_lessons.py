"""Lessons: what this machine got wrong, kept so the next plan does not repeat it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from drishti.lessons import FIXES, RETRY_WORKED, Lesson, Lessons, fix_for, record_failure, same_app


def store(tmp_path: Path, at: float = 100.0) -> Lessons:
    return Lessons.in_data_dir(tmp_path, clock=lambda: at)


def test_a_failed_line_is_kept_and_read_back(tmp_path: Path) -> None:
    lessons = store(tmp_path)
    lesson = lessons.record("Notepad", "click", "stale_target")
    assert lesson is not None
    assert lesson.count == 1 and lesson.code == "stale_target"
    assert lessons.lines("Notepad") == [lesson.line()]
    assert "stale_target" in lessons.lines("Notepad")[0]
    assert FIXES["stale_target"] in lessons.lines("Notepad")[0]


def test_the_same_failure_counts_instead_of_piling_up(tmp_path: Path) -> None:
    lessons = store(tmp_path)
    for _ in range(3):
        lessons.record("Notepad", "click", "stale_target")
    rows = lessons.all()
    assert len(rows) == 1
    assert rows[0].count == 3


def test_the_same_app_however_it_is_spelled(tmp_path: Path) -> None:
    lessons = store(tmp_path)
    lessons.record("Notepad", "click", "stale_target")
    lessons.record("notepad.exe", "click", "stale_target")
    assert len(lessons.all()) == 1
    assert lessons.all()[0].count == 2
    assert lessons.lines("NOTEPAD")


def test_a_retry_that_worked_replaces_the_table_s_guess(tmp_path: Path) -> None:
    lessons = store(tmp_path)
    lessons.record("Excel", "type", "no_ack")
    lessons.record("Excel", "type", "no_ack", retry_worked=True)
    row = lessons.all()[0]
    assert row.fix == RETRY_WORKED
    assert row.count == 2


def test_lessons_are_kept_per_app_and_never_leak_across(tmp_path: Path) -> None:
    lessons = store(tmp_path)
    lessons.record("Notepad", "click", "element_disabled")
    lessons.record("Excel", "click", "element_gone")
    assert [lesson.code for lesson in lessons.for_app("Notepad")] == ["element_disabled"]
    assert lessons.for_app("Chrome") == []


def test_the_caps_keep_the_most_seen(tmp_path: Path) -> None:
    lessons = store(tmp_path)
    for code in ("stale_target", "no_ack", "timeout", "element_gone", "element_disabled", "off_target_element"):
        lessons.record("Notepad", "click", code)
    lessons.record("Notepad", "click", "stale_target")
    lessons.record("Notepad", "click", "stale_target")
    rows = lessons.for_app("Notepad", limit=100)
    assert len(rows) == 6
    assert rows[0].code == "stale_target" and rows[0].count == 3


def test_forgetting_one_app_leaves_the_others(tmp_path: Path) -> None:
    lessons = store(tmp_path)
    lessons.record("Notepad", "click", "stale_target")
    lessons.record("Excel", "click", "stale_target")
    assert lessons.forget("Notepad") == 1
    assert [lesson.app for lesson in lessons.all()] == ["Excel"]
    assert lessons.forget("") == 1
    assert lessons.all() == []


def test_a_broken_file_means_no_lessons_and_still_records(tmp_path: Path) -> None:
    path = tmp_path / "lessons.json"
    path.write_text("{ not json", encoding="utf-8")
    lessons = Lessons(path)
    assert lessons.all() == []
    assert lessons.record("Notepad", "click", "stale_target") is not None
    assert json.loads(path.read_text(encoding="utf-8"))["lessons"]


def test_a_lesson_never_keeps_the_client_s_sentence(tmp_path: Path) -> None:
    """The detail can carry what was typed, so only the code is kept."""
    lessons = store(tmp_path)
    record_failure(lessons, "Notepad", "type", "element_disabled: typed the password hunter2 into a dead field")
    saved = (tmp_path / "lessons.json").read_text(encoding="utf-8")
    assert "hunter2" not in saved
    assert "element_disabled" in saved


def test_a_detail_with_no_known_code_is_kept_as_unclassified(tmp_path: Path) -> None:
    lessons = store(tmp_path)
    lesson = record_failure(lessons, "Notepad", "click", "the client said no")
    assert lesson is not None and lesson.code == "unclassified"
    assert FIXES["unclassified"] in lesson.fix


def test_no_app_and_no_code_means_no_lesson(tmp_path: Path) -> None:
    lessons = store(tmp_path)
    assert lessons.record("", "click", "stale_target") is None
    assert lessons.record("Notepad", "click", "") is None
    assert record_failure(None, "Notepad", "click", "stale_target") is None


@pytest.mark.parametrize("code", sorted(FIXES))
def test_every_known_code_says_what_to_do(code: str) -> None:
    fix = fix_for(code)
    assert fix and fix == FIXES[code]
    assert fix.endswith(".")


def test_a_hand_edited_row_that_makes_no_sense_is_dropped(tmp_path: Path) -> None:
    path = tmp_path / "lessons.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "lessons": [
                    {"app": "Notepad", "verb": "click", "code": "stale_target", "fix": "x", "count": 1, "first": 1, "last": 2},
                    {"app": "Notepad", "verb": "click", "code": "", "fix": "x", "count": 1, "first": 1, "last": 2},
                    {"app": "Notepad", "verb": "click", "code": "no_ack", "fix": "", "count": 1, "first": 1, "last": 2},
                    "not a lesson",
                ],
            }
        ),
        encoding="utf-8",
    )
    rows = Lessons(path).all()
    assert [lesson.code for lesson in rows] == ["stale_target"]


def test_a_row_reads_back_as_the_planner_sees_it() -> None:
    lesson = Lesson(app="Notepad", verb="click", code="stale_target", fix="re-read the screen.", count=2, first=1.0, last=2.0)
    assert lesson.line().startswith("Notepad: click failed 2 times (stale_target). Do this instead:")


def test_a_window_title_reads_the_app_s_lessons(tmp_path: Path) -> None:
    """The engine names the window; the lesson was filed under the app."""
    lessons = store(tmp_path)
    lessons.record("Notepad", "click", "stale_target")
    assert lessons.lines("Untitled - Notepad")
    assert lessons.lines("Notepad - Notepad")


def test_a_different_program_with_the_name_in_it_does_not(tmp_path: Path) -> None:
    lessons = store(tmp_path)
    lessons.record("Notepad", "click", "stale_target")
    assert lessons.lines("Notepad++") == []
    assert lessons.lines("Notepad2") == []


@pytest.mark.parametrize(
    "stored, named, expected",
    [
        ("Notepad", "Notepad", True),
        ("Notepad", "notepad.exe", True),
        ("Notepad", "Untitled - Notepad", True),
        ("Notepad", "Notepad - Notepad", True),
        ("Notepad", "Inbox - Chrome", False),
        ("Notepad", "Notepad++", False),
        ("Notepad", "", False),
    ],
)
def test_how_a_lesson_finds_its_app(stored: str, named: str, expected: bool) -> None:
    assert same_app(stored, named) is expected
