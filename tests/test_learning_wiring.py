"""The wiring: the person can see and forget what was learned."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from drishti.cli import _cmd_lessons, _cmd_skills
from drishti.lessons import Lessons




def test_drishti_lessons_prints_and_forgets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    monkeypatch.setenv("DRISHTI_DATA_DIR", str(tmp_path))
    Lessons.in_data_dir(tmp_path).record("Notepad", "click", "element_disabled")
    assert _cmd_lessons(SimpleNamespace(forget="", json=False, config=None)) == 0
    out = capsys.readouterr().out
    assert "element_disabled" in out and "Notepad" in out
    assert _cmd_lessons(SimpleNamespace(forget="Notepad", json=False, config=None)) == 0
    assert "forgot 1 lesson" in capsys.readouterr().out
    assert Lessons.in_data_dir(tmp_path).all() == []


def test_drishti_lessons_with_nothing_learned_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    monkeypatch.setenv("DRISHTI_DATA_DIR", str(tmp_path))
    assert _cmd_lessons(SimpleNamespace(forget="", json=False, config=None)) == 0
    assert "nothing learned yet" in capsys.readouterr().out


def test_an_imported_skill_lands_in_the_user_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    monkeypatch.setenv("DRISHTI_DATA_DIR", str(tmp_path))
    source = tmp_path / "outside" / "check-a-deploy"
    source.mkdir(parents=True)
    (source / "SKILL.md").write_text(
        "---\nname: check-a-deploy\nwhen: is it deployed\nsteps:\n  - open the deploys page\n---\n", encoding="utf-8"
    )
    code = _cmd_skills(SimpleNamespace(import_from=str(source), overwrite=False, request="", root="", config=None))
    assert code == 0
    assert (tmp_path / "skills" / "check-a-deploy" / "SKILL.md").is_file()
    assert "imported check-a-deploy" in capsys.readouterr().out


def test_skills_with_no_root_lists_every_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    monkeypatch.setenv("DRISHTI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DRISHTI_SKILLS", str(tmp_path / "skills"))
    folder = tmp_path / "skills" / "mine"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("---\nname: mine\nwhen: mine\nsteps:\n  - do it\n---\n", encoding="utf-8")
    assert _cmd_skills(SimpleNamespace(import_from="", overwrite=False, request="", root="", config=None)) == 0
    out = capsys.readouterr().out
    assert "mine:" in out and "make-a-deck:" in out
