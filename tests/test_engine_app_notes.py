"""Per-app notes: how an app name is matched, what a note may be, and the caps.

Notes are the user's own words that reach the model only in the app they were
written for, so the matching rule and the refusals are the whole behaviour worth
pinning.

The module is named once, so pointing NOTES at our module runs the same tests.
"""

from __future__ import annotations

import importlib
import json
import os
from pathlib import Path
from typing import Any

import pytest

NOTES = os.environ.get("DRISHTI_APP_NOTES_MODULE", "vendored.app_notes")


def mod() -> Any:
    return importlib.import_module(NOTES)


def store(tmp_path: Path, content: Any = None) -> Any:
    path = tmp_path / "app-notes.json"
    if content is not None:
        path.write_text(json.dumps(content) if not isinstance(content, str) else content, encoding="utf-8")
    return mod().AppNotes(path)


# ------------------------------------------------------------- matching a name


@pytest.mark.parametrize(
    ("typed", "key"),
    [("Mail", "mail"), ("  Mail  ", "mail"), ("mail.app", "mail"), ("Notepad.EXE", "notepad"), ("", "")],
)
def test_an_app_name_is_compared_without_case_spaces_or_a_suffix(typed: str, key: str) -> None:
    assert mod().app_key(typed) == key


def test_matching_stays_exact_so_mail_never_reaches_mailspring() -> None:
    assert mod().app_key("Mail") != mod().app_key("Mailspring")


def test_a_bundle_name_gets_the_name_the_client_reports() -> None:
    running = [("Mail.app", "Courrier"), ("Notes.app", "Notes")]
    assert mod().shown_name_hint("Mail", running) == "Courrier"
    assert mod().shown_name_hint("Notes", running) is None, "the shown name is the same as the typed one"
    assert mod().shown_name_hint("Calendar", running) is None
    assert mod().shown_name_hint("", running) is None


# ------------------------------------------------------------- what is refused


@pytest.mark.parametrize("name", ["", "   ", None, 5])
def test_an_app_name_that_is_nothing_is_refused(name: Any) -> None:
    with pytest.raises(mod().AppNotesError) as caught:
        mod()._check_app(name)
    assert str(caught.value) == "app name is empty"


def test_a_printable_app_name_is_kept_as_typed_around_its_spaces() -> None:
    assert mod()._check_app("  Notepad  ") == "Notepad"
    with pytest.raises(mod().AppNotesError) as caught:
        mod()._check_app("x" * 300)
    assert "at most 256 characters" in str(caught.value)
    with pytest.raises(mod().AppNotesError):
        mod()._check_app("bad\x00name")


@pytest.mark.parametrize("line", ["", "   ", None, 7])
def test_a_note_that_is_nothing_is_refused(line: Any) -> None:
    with pytest.raises(mod().AppNotesError) as caught:
        mod()._check_line(line)
    assert str(caught.value) == "note is empty"


def test_a_note_is_one_printable_line_of_a_bounded_length() -> None:
    assert mod()._check_line("  sign with Best, Sam  ") == "sign with Best, Sam"
    with pytest.raises(mod().AppNotesError) as caught:
        mod()._check_line("two\nlines")
    assert str(caught.value) == "a note is one line of plain text"
    with pytest.raises(mod().AppNotesError) as caught:
        mod()._check_line("x" * 201)
    assert str(caught.value) == "a note is at most 200 characters"


def test_the_caps_are_the_ones_the_prompt_relies_on() -> None:
    m = mod()
    assert (m.MAX_APPS, m.MAX_LINES, m.MAX_CHARS, m.MAX_APP_NAME) == (10, 5, 200, 256)
    assert m.FILE_NAME == "app-notes.json"


# ------------------------------------------------------------------- the store


def test_notes_live_in_one_file_in_the_data_folder(tmp_path: Path) -> None:
    notes = mod().AppNotes.in_data_dir(tmp_path)
    assert notes.path == tmp_path / "app-notes.json"


def test_a_missing_file_means_no_notes(tmp_path: Path) -> None:
    assert store(tmp_path).all() == {}


def test_stored_notes_are_read_back(tmp_path: Path) -> None:
    notes = store(tmp_path, {"version": 1, "apps": {"Notepad": ["sort by date", "keep it short"]}})
    assert notes.all() == {"Notepad": ["sort by date", "keep it short"]}


def test_notes_are_found_for_an_app_however_its_name_is_written(tmp_path: Path) -> None:
    notes = store(tmp_path, {"version": 1, "apps": {"Notepad": ["sort by date"]}})
    assert notes.for_app("notepad.exe") == ("Notepad", ["sort by date"])
    assert notes.for_app("Notepad") == ("Notepad", ["sort by date"])
    assert notes.for_app("Word") is None
    assert notes.for_app("") is None
    assert notes.for_app(None) is None


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("{", "cannot read"),
        ({"apps": []}, "no apps table"),
        ({"version": 2, "apps": {}}, "unsupported app-notes version"),
        ({"version": True, "apps": {}}, "unsupported app-notes version"),
    ],
)
def test_a_file_that_is_not_ours_is_refused_when_read_directly(content: Any, message: str, tmp_path: Path) -> None:
    with pytest.raises(mod().AppNotesError) as caught:
        store(tmp_path, content).all()
    assert message in str(caught.value)


def test_a_broken_file_means_no_notes_rather_than_a_failed_task(tmp_path: Path) -> None:
    assert store(tmp_path, "{").for_app("Notepad") is None


def test_a_hand_edited_file_is_cut_to_the_caps(tmp_path: Path) -> None:
    apps = {"Notepad": [f"line {i}" for i in range(9)]}
    for i in range(12):
        apps[f"App{i}"] = ["one"]
    apps["   "] = ["no name"]
    apps["Bad"] = "not a list"
    notes = store(tmp_path, {"version": 1, "apps": apps})
    read = notes.all()
    assert len(read) <= mod().MAX_APPS
    assert len(read["Notepad"]) == mod().MAX_LINES
    assert "   " not in read
    assert "Bad" not in read
