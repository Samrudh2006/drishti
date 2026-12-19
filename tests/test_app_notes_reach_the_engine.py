"""A note a person writes about an app has to reach the engine that runs by default.

The vendored brain carries `app_notes` into the prompt; our engine dropped the argument
on the floor (`SessionOurBrain.UNUSED` and `select._NOT_OURS` both listed it), so a
preference stated once about one app was read by nothing. These tests pin the wiring:
the store survives construction, the note is looked up for the app in front, and the
prompt builder is handed it.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from drishti.app_notes import AppNotes
from drishti.engine.adapter import OurBrain
from drishti.engine.session import SessionOurBrain


def engine(**kwargs: Any) -> SessionOurBrain:
    return SessionOurBrain(
        provider=None,
        decider=None,
        ring=None,
        executor=None,
        gate=None,
        clock=None,
        **kwargs,
    )


def test_the_notes_store_is_not_dropped_when_the_engine_is_built(tmp_path: Path) -> None:
    store = AppNotes(tmp_path / "notes.json")
    brain = engine(app_notes=store)
    assert brain.app_notes is store, "the engine that runs by default threw the notes away"


def test_a_note_for_the_app_in_front_is_what_the_prompt_is_handed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = AppNotes(tmp_path / "notes.json")
    store.add("Notepad", "always save as utf-8")
    store.add("Notepad", "never touch the settings menu")
    brain = engine(app_notes=store)

    seen: dict[str, Any] = {}

    def fake_build_context(**kwargs: Any) -> str:
        seen.update(kwargs)
        return "context"

    from drishti.engine import context as context_module

    monkeypatch.setattr(context_module, "build_context", fake_build_context)
    frame = SimpleNamespace(
        meta={"app": "Notepad"},
        jpeg=b"",
        width=100,
        height=100,
        t=0.0,
        at_ms=0,
        display=SimpleNamespace(width_pt=100, height_pt=100),
    )
    brain._messages(frame, "type the report", [])

    assert seen["app_notes"] == (
        "Notepad",
        ["always save as utf-8", "never touch the settings menu"],
    ), "the note the person wrote for Notepad never reached the prompt"


def test_an_app_with_no_notes_is_handed_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = AppNotes(tmp_path / "notes.json")
    store.add("Notepad", "always save as utf-8")
    brain = engine(app_notes=store)

    seen: dict[str, Any] = {}

    def fake_build_context(**kwargs: Any) -> str:
        seen.update(kwargs)
        return "context"

    from drishti.engine import context as context_module

    monkeypatch.setattr(context_module, "build_context", fake_build_context)
    frame = SimpleNamespace(
        meta={"app": "Calculator"},
        jpeg=b"",
        width=100,
        height=100,
        t=0.0,
        at_ms=0,
        display=SimpleNamespace(width_pt=100, height_pt=100),
    )
    brain._messages(frame, "add 2 and 2", [])

    assert seen["app_notes"] is None, "a note written for Notepad must not follow the person into Calculator"


def test_the_two_lists_that_drop_arguments_no_longer_name_the_notes() -> None:
    from drishti.engine import select

    assert "app_notes" not in SessionOurBrain.UNUSED
    assert "app_notes" not in select._NOT_OURS
