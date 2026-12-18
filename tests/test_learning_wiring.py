"""The wiring: both engines get the lines, and the person can see and forget what was learned."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from drishti.cli import _cmd_lessons, _cmd_skills
from drishti.intelligence import catalogue
from drishti.lessons import Lessons

vendored_brain = pytest.importorskip("drishti.brain.loop")
Brain = vendored_brain.Brain
from drishti.clock import SessionClock  # noqa: E402
from drishti.engine.safety import SafetyGate  # noqa: E402
from drishti.engine.tasks import TaskStore  # noqa: E402
from drishti.killswitch import KillSwitch  # noqa: E402

from tests.test_engine_vendored_parity import Provider, Ring, Sink  # noqa: E402


def vendored(tmp_path: Path, **extra: Any) -> Any:
    return Brain(
        provider=Provider([]),
        decider=None,
        ring=Ring(),
        executor=Sink(),
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        printer=lambda message: None,
        config=type(
            "Config",
            (),
            {
                "max_turns": 2,
                "model_call_timeout_s": 30.0,
                "model_first_token_s": 20.0,
                "coordinate_space": "",
                "background": False,
                "guide": False,
                "dry_run": True,
                "task_output_tokens": 600,
            },
        )(),
        **extra,
    )


def test_the_vendored_brain_hands_the_planner_what_it_learned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = Lessons.in_data_dir(tmp_path)
    store.record("Notepad", "click", "stale_target")
    brain = vendored(tmp_path, lessons=store, skills=[])
    brain.task = "type hello"
    monkeypatch.setattr(Brain, "notes_app", lambda self: "Notepad")
    lines = brain.learned_lines()
    assert len(lines) == 1 and "stale_target" in lines[0]


def test_the_vendored_brain_with_no_lessons_says_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    brain = vendored(tmp_path)
    brain.task = "type hello"
    monkeypatch.setattr(Brain, "notes_app", lambda self: "Notepad")
    assert brain.learned_lines() == []


def test_the_vendored_brain_names_the_skill_that_covers_the_task(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = tmp_path / "skills" / "make-a-deck"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        "---\nname: make-a-deck\nwhen: make a deck\nsteps:\n  - make a deck about {topic}\n---\n", encoding="utf-8"
    )
    brain = vendored(tmp_path, skills=catalogue("", roots_=[tmp_path / "skills"]))
    brain.task = "make a deck about ASR"
    monkeypatch.setattr(Brain, "notes_app", lambda self: None)
    lines = brain.learned_lines()
    assert lines and lines[0].startswith("A skill on this machine covers this task: make-a-deck")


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
