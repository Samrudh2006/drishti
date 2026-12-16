"""Draft skills: shown step by step, accepted only after a full run in review."""

from __future__ import annotations

from pathlib import Path

import pytest

from drishti.drafts import accept, gate, is_draft, mark_draft, run_review
from drishti.skills import SkillError, load_skill


def make_skill(folder: Path, *, draft: bool = True) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        "---\n"
        "name: check-a-deploy\n"
        "when: is it deployed\n"
        + ("draft: true\n" if draft else "")
        + "steps:\n"
        "  - open the deploys page\n"
        "  - read the newest row\n"
        "  - say the status\n"
        "---\n"
        "Guidance.\n",
        encoding="utf-8",
    )
    return folder


def test_a_draft_says_so_in_its_front_matter(tmp_path: Path) -> None:
    skill = load_skill(make_skill(tmp_path / "check-a-deploy"))
    assert is_draft(skill)


def test_a_finished_skill_is_not_a_draft(tmp_path: Path) -> None:
    assert not is_draft(load_skill(make_skill(tmp_path / "check-a-deploy", draft=False)))


def test_a_marker_file_also_makes_it_a_draft(tmp_path: Path) -> None:
    folder = make_skill(tmp_path / "check-a-deploy", draft=False)
    (folder / "DRAFT").write_text("x", encoding="utf-8")
    assert is_draft(load_skill(folder))


def test_review_shows_every_step_and_runs_only_what_is_allowed(tmp_path: Path) -> None:
    skill = load_skill(make_skill(tmp_path / "check-a-deploy"))
    asked: list[str] = []
    ran: list[str] = []

    def ask(step: str) -> bool:
        asked.append(step)
        return True

    review = run_review(skill, ask=ask, execute=lambda step: (ran.append(step) or (True, ""),)[0])
    assert asked == list(skill.steps)
    assert ran == list(skill.steps)
    assert review.completed
    assert "[did] open the deploys page" in review.render()


def test_a_no_stops_the_review_instead_of_asking_on(tmp_path: Path) -> None:
    skill = load_skill(make_skill(tmp_path / "check-a-deploy"))
    review = run_review(skill, ask=lambda step: step != "read the newest row",
                        execute=lambda step: (True, ""))
    assert not review.completed
    assert review.refused == ["read the newest row"]
    assert review.ran == ["open the deploys page"]
    assert "[no]" in review.render()


def test_a_failed_step_ends_the_review(tmp_path: Path) -> None:
    skill = load_skill(make_skill(tmp_path / "check-a-deploy"))
    review = run_review(skill, ask=lambda step: True,
                        execute=lambda step: (step != "read the newest row", ""))
    assert not review.completed
    assert review.ran == ["open the deploys page"]


def test_a_draft_is_accepted_after_one_full_review(tmp_path: Path) -> None:
    skill = load_skill(make_skill(tmp_path / "check-a-deploy"))
    review = run_review(skill, ask=lambda step: True, execute=lambda step: (True, ""))
    accept(skill, review)
    assert not is_draft(load_skill(skill.path))


def test_a_refused_step_cannot_be_accepted_away(tmp_path: Path) -> None:
    skill = load_skill(make_skill(tmp_path / "check-a-deploy"))
    review = run_review(skill, ask=lambda step: False, execute=lambda step: (True, ""))
    with pytest.raises(SkillError):
        accept(skill, review)
    assert is_draft(load_skill(skill.path))


def test_marking_a_skill_as_a_draft_is_reversible_by_accepting_it(tmp_path: Path) -> None:
    skill = load_skill(make_skill(tmp_path / "check-a-deploy", draft=False))
    mark_draft(skill, why="drafted from the deploys page")
    assert is_draft(load_skill(skill.path))
    assert (skill.path / "DRAFT").read_text(encoding="utf-8").startswith("drafted")
    review = run_review(skill, ask=lambda step: True, execute=lambda step: (True, ""))
    accept(skill, review)
    assert not is_draft(load_skill(skill.path))
    assert not (skill.path / "DRAFT").exists()


def test_a_finished_skill_is_not_reviewed_at_all(tmp_path: Path) -> None:
    skill = load_skill(make_skill(tmp_path / "check-a-deploy", draft=False))
    assert gate(skill, ask=lambda step: False, execute=lambda step: (True, "")) is None


def test_the_gate_reviews_a_draft(tmp_path: Path) -> None:
    skill = load_skill(make_skill(tmp_path / "check-a-deploy"))
    review = gate(skill, ask=lambda step: True, execute=lambda step: (True, ""))
    assert review is not None and review.completed
