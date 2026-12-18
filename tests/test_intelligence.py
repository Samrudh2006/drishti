"""What this machine knows about the task in front of it: a skill that covers it, and
what has gone wrong in this app before."""

from __future__ import annotations

from pathlib import Path

import pytest

from drishti.intelligence import brief, catalogue, covers, lesson_lines, roots, skill_lines, user_root
from drishti.lessons import Lessons
from drishti.skills import load_skill


def write_skill(root: Path, name: str, when: str, steps: list[str]) -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    body = "\n".join(f"  - {step}" for step in steps)
    (folder / "SKILL.md").write_text(f"---\nname: {name}\nwhen: {when}\nsteps:\n{body}\n---\n", encoding="utf-8")
    return folder


def test_a_whole_trigger_phrase_covers_the_task(tmp_path: Path) -> None:
    skill = load_skill(write_skill(tmp_path, "make-a-deck", "make a deck, slides", ["make a deck about {topic}"]))
    assert covers(skill, "make me a deck about Telugu ASR")
    assert covers(skill, "can you make a deck please")


def test_every_content_word_of_a_phrase_covers_it(tmp_path: Path) -> None:
    skill = load_skill(write_skill(tmp_path, "make-a-deck", "make a deck", ["make a deck about {topic}"]))
    assert covers(skill, "make a deck for the review")


def test_a_partial_overlap_does_not(tmp_path: Path) -> None:
    """`skills.match` is loose on purpose; naming a skill's steps as the plan is not."""
    skill = load_skill(write_skill(tmp_path, "read-a-form", "read this form, read this receipt", ["read it"]))
    assert not covers(skill, "what is this")
    assert not covers(skill, "read this email from my manager")


def test_the_skill_s_steps_are_named_in_order(tmp_path: Path) -> None:
    write_skill(tmp_path, "make-a-deck", "make a deck", ["make a deck about {topic}", "open the file"])
    lines = skill_lines("make a deck about ASR", catalogue("", roots_=[tmp_path]))
    assert len(lines) == 1
    assert "1) make a deck about {topic}" in lines[0] and "2) open the file" in lines[0]
    assert "make-a-deck" in lines[0]


def test_no_skill_and_no_lesson_means_no_lines(tmp_path: Path) -> None:
    assert skill_lines("what is the weather", catalogue("", roots_=[tmp_path])) == []
    assert brief(task="what is the weather", app="Notepad", lessons=Lessons(tmp_path / "lessons.json")) == []


def test_an_imported_skill_replaces_the_one_that_shipped(tmp_path: Path) -> None:
    shipped, mine = tmp_path / "shipped", tmp_path / "mine"
    write_skill(shipped, "make-a-deck", "make a deck", ["the shipped step"])
    write_skill(mine, "make-a-deck", "make a deck", ["the step i edited"])
    found = catalogue("", roots_=[mine, shipped])
    assert [skill.name for skill in found] == ["make-a-deck"]
    assert found[0].steps == ("the step i edited",)


def test_the_user_folder_is_where_an_import_lands(tmp_path: Path) -> None:
    assert user_root(tmp_path) == tmp_path / "skills"
    assert user_root(tmp_path / "skills") not in roots(str(tmp_path))


def test_roots_are_read_most_specific_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRISHTI_SKILLS", str(tmp_path / "env-skills"))
    (tmp_path / "env-skills").mkdir()
    (tmp_path / "skills").mkdir()
    found = roots(tmp_path)
    assert found[0] == tmp_path / "env-skills"
    assert tmp_path / "skills" in found


def test_lessons_are_only_the_app_in_front(tmp_path: Path) -> None:
    store = Lessons.in_data_dir(tmp_path)
    store.record("Notepad", "click", "stale_target")
    store.record("Excel", "click", "element_gone")
    assert len(lesson_lines("Notepad", store)) == 1
    assert "stale_target" in lesson_lines("Notepad", store)[0]
    assert lesson_lines("Chrome", store) == []
    assert lesson_lines(None, store) == []
    assert lesson_lines("Notepad", None) == []


def test_the_brief_puts_the_skill_before_the_lessons(tmp_path: Path) -> None:
    write_skill(tmp_path / "skills", "make-a-deck", "make a deck", ["make a deck about {topic}"])
    store = Lessons.in_data_dir(tmp_path)
    store.record("Notepad", "click", "stale_target")
    lines = brief(
        task="make a deck about ASR",
        app="Notepad",
        lessons=store,
        skills=catalogue("", roots_=[tmp_path / "skills"]),
    )
    assert lines[0].startswith("A skill on this machine covers this task")
    assert "stale_target" in lines[1]


def test_a_broken_lessons_file_is_no_lines_not_a_failure(tmp_path: Path) -> None:
    path = tmp_path / "lessons.json"
    path.write_text("not json at all", encoding="utf-8")
    assert brief(task="anything", app="Notepad", lessons=Lessons(path)) == []
