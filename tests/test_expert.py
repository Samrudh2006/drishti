"""Instant expert: what this is, what it means, and what to do - without guessing."""

from __future__ import annotations

import pytest

from drishti.expert import (
    CATALOGUE,
    Screen,
    describe_element,
    explain,
    names_an_element,
    recognise,
    summary,
)
from drishti.structure.elements import Element


def element(eid: str, role: str, name: str = "", **kwargs: object) -> Element:
    return Element(eid=eid, role=role, name=name, **kwargs)  # type: ignore[arg-type]


def code_error() -> Screen:
    return Screen(
        window_title="main.py - Visual Studio Code",
        text=(
            "Traceback (most recent call last):\n"
            '  File "main.py", line 4, in <module>\n'
            "ModuleNotFoundError: No module named 'openpyxl'"
        ),
    )


# -- the catalogue ----------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("ModuleNotFoundError: No module named 'requests'", "a missing Python package"),
        ("'ffmpeg' is not recognized as an internal or external command", "a command the shell cannot find"),
        ("PermissionError: [Errno 13] Permission denied: 'out.csv'", "a permission refusal"),
        ("FileNotFoundError: No such file or directory: 'data.csv'", "a missing file or path"),
        ("ssl.SSLCertVerificationError: certificate verify failed", "a certificate problem"),
        ("Error: connect ECONNREFUSED 127.0.0.1:8000", "a refused connection"),
        ("OSError: [Errno 98] Address already in use", "a port already taken"),
        ("MemoryError", "running out of memory"),
        ("OSError: [Errno 28] No space left on device", "a full disk"),
        ("Windows protected your PC", "the Windows app warning"),
        ("CONFLICT (content): Merge conflict in README.md", "a git merge conflict"),
        ("HTTP 403 Forbidden", "an authentication refusal from a server"),
        ("404 Not Found", "a missing page or endpoint"),
        ("502 Bad Gateway", "a server-side failure"),
        ("Error 429: too many requests", "a rate limit"),
    ],
)
def test_every_catalogue_entry_recognises_its_own_error(text: str, name: str) -> None:
    known = recognise(text)
    assert known is not None, text
    assert known.name == name


def test_every_entry_has_a_meaning_and_a_next_step() -> None:
    for known in CATALOGUE:
        assert len(known.meaning) > 30, known.name
        assert known.next_step, known.name
        assert not known.meaning.endswith("."), "the renderer adds the full stop"


def test_an_unknown_error_is_not_guessed() -> None:
    assert recognise("Something odd happened with the frobnicator") is None


# -- the explanation --------------------------------------------------------


def test_a_known_error_is_explained_with_where_it_was_read() -> None:
    said = explain(code_error())
    assert said.recognised
    assert "a missing Python package" in said.what
    assert "Visual Studio Code" in said.what
    assert "Next:" in said.next_step
    assert "main.py" in said.read_from


def test_the_explanation_is_three_short_lines() -> None:
    said = explain(code_error())
    assert len(said.lines()) == 3
    assert all(line.endswith(".") for line in said.lines() if line)
    assert said.render().count("\n") >= 3


def test_an_unknown_screen_says_so_and_still_helps() -> None:
    screen = Screen(
        window_title="Untitled - Notepad",
        elements=[element("1", "edit", "Text editor"), element("2", "button", "Save")],
    )
    said = explain(screen)
    assert not said.recognised
    assert "do not recognise" in said.meaning
    assert "rather say that than guess" in said.meaning
    assert "Save" in said.next_step


def test_a_dialog_gets_its_primary_button_named() -> None:
    screen = Screen(
        window_title="Delete file",
        elements=[
            element("1", "text", "Are you sure you want to delete this file?"),
            element("2", "button", "Yes"),
            element("3", "button", "Cancel"),
        ],
    )
    said = explain(screen)
    assert "a dialog asking for a decision" in said.what
    assert '"Yes"' in said.next_step
    assert '"Cancel"' in said.next_step


def test_a_form_is_named_as_a_form() -> None:
    screen = Screen(
        window_title="Sign in - Chrome",
        url="https://example.com/login",
        elements=[element("1", "edit", "Email"), element("2", "edit", "Password"),
                  element("3", "button", "Sign in")],
    )
    said = explain(screen)
    assert "a form waiting to be filled in" in said.what


def test_the_app_is_named_from_the_window_title() -> None:
    said = explain(code_error())
    assert "Visual Studio Code" in said.what
    assert "Visual Studio Code" in said.read_from


def test_an_empty_screen_does_not_pretend_to_see_anything() -> None:
    said = explain(Screen())
    assert not said.recognised
    assert said.read_from == "nothing readable on this screen"
    assert "tell me what you were trying to do" in said.next_step


# -- one element ------------------------------------------------------------


def test_an_instruction_naming_a_button_finds_it() -> None:
    screen = Screen(elements=[element("1", "button", "Save"), element("2", "button", "Cancel")])
    found = names_an_element("what does the Save button do", screen)
    assert found is not None and found.name == "Save"


def test_no_named_element_returns_nothing_rather_than_the_first_one() -> None:
    screen = Screen(elements=[element("1", "button", "Save")])
    assert names_an_element("explain the printer", screen) is None


def test_describing_an_element_says_role_name_and_state() -> None:
    said = describe_element(element("1", "edit", "Email", value="a@b.com", enabled=False))
    assert said == "edit 'Email', showing \"a@b.com\", currently disabled"


def test_the_summary_counts_the_tree() -> None:
    screen = Screen(elements=[element("1", "button", "A"), element("2", "button", "B"),
                              element("3", "edit", "C")])
    assert summary(screen) == "button x2, edit x1"
    assert summary(Screen()) == "no elements"
