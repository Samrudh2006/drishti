"""An application name is a name, not a file in whatever folder we started in.

`open Notepad` was refused with "Drishti does not open its own configuration or key
files" whenever the client's working directory happened to sit inside its own state
folder: the guard resolved the bare name against the current directory, found it
inside the private root, and refused. The sentence names a file the person never
mentioned, and the action it blocks is the most ordinary one there is.

The private-file guard still has to work, so both directions are pinned here: a
bare name is an application, a path is a path, and our own file names are refused
even bare.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from drishti.engine import protected
from drishti.engine.commands import Command


def opened(target: str) -> str:
    """The refusal for `open <target>`, or '' when it is allowed."""
    return protected.command_refusal(Command(verb="open", args={"target": target}, raw=f'open "{target}"'), "", [])


@pytest.fixture()
def inside_private_state():
    """A working directory inside Drishti's own state folder, removed afterwards."""
    folder = Path.home() / ".drishti" / "pytest-open-targets"
    folder.mkdir(parents=True, exist_ok=True)
    before = os.getcwd()
    os.chdir(folder)
    try:
        yield folder
    finally:
        os.chdir(before)
        try:
            folder.rmdir()
        except OSError:
            pass


def test_an_app_name_opens_from_inside_the_private_folder(inside_private_state: Path) -> None:
    assert opened("Notepad") == "", "a bare name is not a path, whatever the working directory is"


def test_another_app_name_opens_too(inside_private_state: Path) -> None:
    assert opened("Calculator") == ""


def test_an_app_name_that_is_not_installed_is_not_refused_as_a_file(inside_private_state: Path) -> None:
    """The launch attempt is what should fail, with the launcher's own reason."""
    assert opened("MissingApp.exe") == ""


def test_our_own_file_is_refused_by_name_even_bare(inside_private_state: Path) -> None:
    assert "configuration or key files" in opened("drishti.toml")


def test_a_path_into_the_private_folder_is_refused(inside_private_state: Path) -> None:
    assert "configuration or key files" in opened(str(inside_private_state / "drishti.toml"))


def test_a_relative_path_that_lands_in_the_private_folder_is_refused(inside_private_state: Path) -> None:
    assert "configuration or key files" in opened("./notes.txt")


def test_a_drive_letter_path_is_treated_as_a_path(inside_private_state: Path) -> None:
    assert "configuration or key files" in opened("C:\\Users\\sam\\.drishti\\drishti.toml")


def test_a_terminal_is_still_refused(inside_private_state: Path) -> None:
    assert "terminal" in opened("pwsh")


def test_a_url_is_not_a_path() -> None:
    assert opened("https://example.com") == ""


@pytest.mark.parametrize(
    ("target", "shaped"),
    [
        ("Notepad", False),
        ("Notepad.exe", False),
        ("drishti.toml", False),
        ("~/notes.txt", True),
        ("./notes.txt", True),
        ("../notes.txt", True),
        ("/etc/hosts", True),
        ("C:\\Windows\\notepad.exe", True),
        ("\\\\server\\share\\x.txt", True),
    ],
)
def test_what_counts_as_a_path(target: str, shaped: bool) -> None:
    assert protected.path_shaped(target) is shaped
