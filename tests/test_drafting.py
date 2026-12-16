"""Drafting a skill from structure: controls, entry points, and a reviewable draft."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from drishti.browser.cdp import available, open_page
from drishti.drafting import draft_skill, inspect, steps_for
from drishti.drafts import is_draft
from drishti.skills import SkillError
from drishti.structure.elements import Element

PAGE = """<!doctype html><html><body>
  <h1>Deploys</h1>
  <input id="q" placeholder="Search deploys">
  <button id="go">Search</button>
  <a href="#x">Docs</a>
  <div id="out">idle</div>
</body></html>"""


def element(eid: str, role: str, name: str, **kwargs: object) -> Element:
    return Element(eid=eid, role=role, name=name, **kwargs)  # type: ignore[arg-type]


def synthetic() -> list[Element]:
    return [
        element("1", "heading", "Deploys"),
        element("2", "edit", "Search deploys"),
        element("3", "button", "Search"),
        element("4", "link", "Docs"),
    ]


# -- reading the structure --------------------------------------------------


def test_the_controls_are_listed_with_their_roles_and_names() -> None:
    found = inspect(synthetic(), app="Deploys page")
    assert [control.label() for control in found.controls][:2] == [
        "heading 'Deploys'",
        "edit 'Search deploys'",
    ]


def test_the_search_field_and_its_button_are_the_entry_points() -> None:
    found = inspect(synthetic())
    assert [control.name for control in found.entry_points] == ["Search deploys", "Search"]


def test_a_search_field_without_a_button_says_so() -> None:
    found = inspect([element("1", "edit", "Search here"), element("2", "link", "Docs")])
    assert found.entry_points[0].name == "Search here"
    assert any("no obvious button" in note for note in found.notes)


def test_a_form_of_fields_is_named_in_order() -> None:
    found = inspect([element("1", "edit", "Email"), element("2", "edit", "Password")])
    assert [control.name for control in found.entry_points] == ["Email"]
    assert any("2 fields" in note for note in found.notes)


def test_a_screen_with_nothing_to_type_in_starts_by_pressing() -> None:
    found = inspect([element("1", "button", "Continue")])
    assert found.entry_points[0].name == "Continue"


def test_an_empty_structure_says_it_cannot_draft_anything() -> None:
    found = inspect([])
    assert found.controls == []
    assert any("no skill can be drafted" in note for note in found.notes)
    assert steps_for(found) == ["look at the screen and say what is on it"]


def test_duplicate_controls_are_collapsed() -> None:
    found = inspect([element("1", "button", "Go"), element("2", "button", "Go")])
    assert len(found.controls) == 1


# -- the draft --------------------------------------------------------------


def test_the_steps_name_elements_and_leave_values_as_gaps() -> None:
    found = inspect(synthetic())
    steps = steps_for(found)
    assert steps[0] == "type into the edit named 'Search deploys' with {search_deploys_value}"
    assert steps[1] == "press the button named 'Search'"
    assert steps[-1].startswith("read the result")


def test_a_draft_skill_is_written_as_a_draft(tmp_path: Path) -> None:
    found = inspect(synthetic(), app="Deploys page")
    skill = draft_skill(found, tmp_path / "check-deploys", name="check-deploys",
                        when=["check the deploys", "is it deployed"])
    assert skill.name == "check-deploys"
    assert is_draft(skill)
    assert (skill.path / "DRAFT").is_file()
    assert skill.steps[0].startswith("type into the edit named")


def test_the_replay_names_elements_rather_than_points(tmp_path: Path) -> None:
    found = inspect(synthetic())
    skill = draft_skill(found, tmp_path / "check-deploys", name="check-deploys", when=["check deploys"])
    replay = json.loads((skill.path / "replay.json").read_text(encoding="utf-8"))
    assert replay["draft"] is True
    assert replay["steps"][0]["target"] == "Search deploys"
    assert replay["steps"][0]["gap"] == "search_deploys_value"
    assert "rect" not in json.dumps(replay) and "x" not in replay["steps"][0]


def test_the_skill_md_records_what_the_structure_showed(tmp_path: Path) -> None:
    skill = draft_skill(inspect(synthetic(), app="Deploys page"), tmp_path / "check-deploys",
                        name="check-deploys", when=["check deploys"])
    text = (skill.path / "SKILL.md").read_text(encoding="utf-8")
    assert "What the structure showed" in text
    assert "edit 'Search deploys'" in text
    assert "draft: true" in text


def test_a_draft_needs_a_trigger_phrase(tmp_path: Path) -> None:
    with pytest.raises(SkillError):
        draft_skill(inspect(synthetic()), tmp_path / "x", name="x", when=[])


def test_a_draft_needs_a_valid_name(tmp_path: Path) -> None:
    with pytest.raises(SkillError):
        draft_skill(inspect(synthetic()), tmp_path / "x", name="Not A Name", when=["x"])


# -- against a real page ----------------------------------------------------


@pytest.mark.skipif(not available(), reason="no Chromium on this machine")
def test_a_real_page_drafts_a_skill_that_loads_and_runs_in_review(tmp_path: Path) -> None:
    chrome, page = open_page("about:blank", headless=True)
    try:
        page.navigate("data:text/html," + PAGE.replace("\n", " "))
        found = inspect(page.elements(), app="Deploys page", source="data:")
    finally:
        page.close()
        chrome.close()

    names = [control.name for control in found.controls]
    assert any("Search" in name for name in names), names
    skill = draft_skill(found, tmp_path / "check-deploys", name="check-deploys",
                        when=["check the deploys"])
    assert is_draft(skill)
    assert any("named 'Search" in step for step in skill.steps), skill.steps
