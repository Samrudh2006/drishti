"""Skills: a directory the brain can match a request to, and fixed steps inside."""

from __future__ import annotations

from pathlib import Path

import pytest

from drishti.skills import SkillError, load_skill, load_skills, match

SKILL = """---
name: make-a-deck
when: make a presentation, deck, slides
steps:
  - make a presentation about {topic}
  - open the file
---
Body text for the model.
"""


def write_skill(root: Path, folder: str, text: str = SKILL) -> Path:
    path = root / folder
    path.mkdir(parents=True)
    (path / "SKILL.md").write_text(text, encoding="utf-8")
    return path


def test_a_skill_loads_with_its_triggers_and_steps(tmp_path: Path) -> None:
    skill = load_skill(write_skill(tmp_path, "make-a-deck"))
    assert skill.name == "make-a-deck"
    assert "slides" in skill.when
    assert skill.steps[0].startswith("make a presentation about")
    assert skill.body.startswith("Body text")


def test_scripts_beside_the_skill_are_found(tmp_path: Path) -> None:
    path = write_skill(tmp_path, "make-a-deck")
    (path / "run.py").write_text("print('hi')\n", encoding="utf-8")
    skill = load_skill(path)
    assert [p.name for p in skill.scripts] == ["run.py"]


def test_matching_prefers_the_specific_phrase(tmp_path: Path) -> None:
    write_skill(tmp_path, "make-a-deck")
    write_skill(
        tmp_path,
        "daily-report",
        "---\nname: daily-report\nwhen: daily report, standup\nsteps:\n  - write a report about today\n---\n",
    )
    skills = load_skills(tmp_path)
    assert match("make me a deck about Telugu ASR", skills).name == "make-a-deck"  # type: ignore[union-attr]
    assert match("can you make me a deck please", skills).name == "make-a-deck"  # type: ignore[union-attr]
    assert match("slides on speech models", skills).name == "make-a-deck"  # type: ignore[union-attr]
    assert match("give me my daily report", skills).name == "daily-report"  # type: ignore[union-attr]
    assert match("what is the weather", skills) is None


def test_steps_expand_and_leave_unknown_placeholders_visible(tmp_path: Path) -> None:
    skill = load_skill(write_skill(tmp_path, "make-a-deck"))
    steps = skill.expand(topic="Telugu ASR")
    assert steps[0] == "make a presentation about Telugu ASR"
    assert skill.unresolved == ["topic"]
    assert "{topic}" in skill.expand()[0]


def test_a_broken_skill_names_what_is_wrong(tmp_path: Path) -> None:
    with pytest.raises(SkillError):
        load_skill(write_skill(tmp_path, "no-front", "# just markdown\n"))
    with pytest.raises(SkillError):
        load_skill(write_skill(tmp_path, "no-steps", "---\nname: x\nwhen: y\n---\nbody\n"))
    with pytest.raises(SkillError):
        load_skill(write_skill(tmp_path, "bad-name", "---\nname: Bad Name\nwhen: y\nsteps:\n  - a\n---\n"))


def test_a_missing_folder_is_empty_not_an_error(tmp_path: Path) -> None:
    assert load_skills(tmp_path / "nope") == []


def test_the_shipped_skills_load() -> None:
    skills = load_skills(Path("skills"))
    assert {skill.name for skill in skills} >= {"make-a-deck", "daily-report"}
    assert match("make me a ppt about speech models", skills) is not None
