"""The skill pack: the jobs it ships, how they are found, and how an outside skill comes in."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from drishti.intent import classify, should_act
from drishti.skills import (
    CAPABILITIES,
    SkillError,
    import_skill,
    load_skills,
    match,
    tool_paths,
    warnings_for,
)

ROOT = Path("skills")
EVALS = Path("evals/tenglish_questions.json")


def evals() -> dict[str, list[dict[str, str]]]:
    with open(EVALS, encoding="utf-8") as handle:
        return json.load(handle)


def pack() -> list:
    return load_skills(ROOT)


# -- the six jobs exist and are findable -----------------------------------


def test_every_job_from_the_use_case_list_is_a_skill() -> None:
    names = {skill.name for skill in pack()}
    assert {
        "mail-brief",
        "instant-expert",
        "draw-while-talking",
        "video-editor",
        "fix-its-mistakes",
    } <= names


@pytest.mark.parametrize("case", evals()["skills"], ids=lambda case: case["text"])
def test_a_request_finds_the_skill_it_names(case: dict[str, str]) -> None:
    chosen = match(case["text"], pack())
    assert chosen is not None, case["text"]
    assert chosen.name == case["skill"], f"{case['text']!r} went to {chosen.name}"


def test_every_skill_has_a_name_a_trigger_and_steps() -> None:
    for skill in pack():
        assert skill.name and skill.when and skill.steps, skill.name


def test_no_skill_has_a_warning() -> None:
    notes = [note for skill in pack() for note in warnings_for(skill)]
    assert notes == []


def test_every_declared_need_is_a_capability_this_build_has() -> None:
    for skill in pack():
        for need in skill.needs:
            assert need in CAPABILITIES, f"{skill.name}: {need}"


# -- the hard rules, checked on the files themselves -----------------------


def test_the_mail_skills_read_and_draft_but_never_send() -> None:
    """Reading and drafting only. A 'send' step in either would be the rule broken on disk.

    `mail-brief` reads the inbox and stops at opening the most urgent one; `draft-a-reply`
    types a draft and stops before Send. Neither has a step that sends, and both say so.
    """
    brief = next(skill for skill in pack() if skill.name == "mail-brief")
    brief_text = (brief.path / "SKILL.md").read_text(encoding="utf-8").lower()
    assert "no reply" in brief_text or "never send" in brief_text
    assert any("stop" in step.lower() for step in brief.steps)

    reply = next(skill for skill in pack() if skill.name == "draft-a-reply")
    assert reply.steps[-1].lower().startswith("show him the draft and stop before send")
    assert "gate's question" in (reply.path / "SKILL.md").read_text(encoding="utf-8").lower()

    for skill in (brief, reply):
        for step in skill.steps:
            assert not step.lower().startswith(("tool: gmail.send", "shell: sendmail")), step


def test_the_camera_skill_asks_before_opening_the_lens() -> None:
    skill = next(skill for skill in pack() if skill.name == "read-a-label")
    assert "camera" in skill.needs
    assert any("ask" in step.lower() for step in skill.steps)


def test_the_video_skill_checks_what_came_out() -> None:
    skill = next(skill for skill in pack() if skill.name == "video-editor")
    assert any("check" in step.lower() for step in skill.steps)
    assert "ffmpeg" in skill.needs


# -- repair commands are instructions, not questions ----------------------


@pytest.mark.parametrize("case", evals()["repair"], ids=lambda case: case["text"])
def test_a_repair_command_is_acted_on(case: dict[str, str]) -> None:
    intent = classify(case["text"])
    assert intent.kind == "instruction", f"{case['text']!r} -> {intent.kind}"
    assert should_act(intent)


@pytest.mark.parametrize(
    "case",
    [case for case in evals()["media"] if case["action"] != "now"],
    ids=lambda case: case["text"],
)
def test_a_media_command_is_acted_on(case: dict[str, str]) -> None:
    assert classify(case["text"]).kind == "instruction"


@pytest.mark.parametrize(
    "case",
    [case for case in evals()["media"] if case["action"] == "now"],
    ids=lambda case: case["text"],
)
def test_asking_what_is_playing_is_a_question_not_a_command(case: dict[str, str]) -> None:
    """The gate stays shut: the answer is read from the session, nothing is pressed."""
    intent = classify(case["text"])
    assert intent.kind == "question"
    assert not should_act(intent)


# -- importing an outside skill -------------------------------------------


def write_skill(folder: Path, name: str = "check-a-deploy", needs: str = "browser") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        "---\n"
        f"name: {name}\n"
        "when: is it deployed, check the deploy\n"
        f"needs: {needs}\n"
        "steps:\n"
        "  - tool: browser.open https://example.com\n"
        "  - read the newest row and say its status\n"
        "---\n"
        "Guidance for the model.\n",
        encoding="utf-8",
    )
    (folder / "scripts").mkdir(exist_ok=True)
    (folder / "scripts" / "helper.py").write_text("print('hi')\n", encoding="utf-8")
    return folder


def test_an_outside_skill_is_imported_with_its_scripts(tmp_path: Path) -> None:
    source = write_skill(tmp_path / "incoming")
    root = tmp_path / "skills"
    imported = import_skill(source, root)
    assert imported.name == "check-a-deploy"
    assert (root / "check-a-deploy" / "SKILL.md").is_file()
    assert (root / "check-a-deploy" / "scripts" / "helper.py").is_file()
    assert tool_paths(imported) == ["browser.open https://example.com"]


def test_an_imported_skill_is_found_by_its_own_phrases(tmp_path: Path) -> None:
    import_skill(write_skill(tmp_path / "incoming"), tmp_path / "skills")
    chosen = match("is it deployed", load_skills(tmp_path / "skills"))
    assert chosen is not None and chosen.name == "check-a-deploy"


def test_an_import_does_not_replace_an_existing_skill_by_accident(tmp_path: Path) -> None:
    source = write_skill(tmp_path / "incoming")
    import_skill(source, tmp_path / "skills")
    with pytest.raises(SkillError):
        import_skill(source, tmp_path / "skills")
    assert import_skill(source, tmp_path / "skills", overwrite=True).name == "check-a-deploy"


def test_a_folder_without_a_skill_file_is_refused(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillError):
        import_skill(empty, tmp_path / "skills")


def test_a_skill_with_a_bad_name_is_refused(tmp_path: Path) -> None:
    source = write_skill(tmp_path / "incoming", name="Not A Name")
    with pytest.raises(SkillError):
        import_skill(source, tmp_path / "skills")


def test_a_skill_needing_an_unknown_tool_loads_with_a_warning(tmp_path: Path) -> None:
    imported = import_skill(write_skill(tmp_path / "incoming", needs="telepathy"), tmp_path / "skills")
    notes = warnings_for(imported)
    assert any("telepathy" in note for note in notes)
