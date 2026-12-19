"""The data folder is private, and it is the folder every store shares.

`mkdir(mode=0o700)` only applies at creation, so a folder made under a looser umask
before this rule existed stayed readable - and the only thing that ever checked was the
control socket's own path. A person's notes and journal sat in a world-readable folder
and nothing noticed.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from drishti.private_dir import ensure_private

posix = pytest.mark.skipif(os.name == "nt", reason="this asserts POSIX modes")


def mode_of(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@posix
def test_a_folder_made_looser_is_tightened(tmp_path: Path) -> None:
    folder = tmp_path / "data"
    folder.mkdir(mode=0o755)
    (folder / "notes.json").write_text("{}", encoding="utf-8")
    ensure_private(folder)
    assert mode_of(folder) == 0o700, oct(mode_of(folder))
    assert (folder / "notes.json").exists(), "tightening must not touch what is inside"


@posix
def test_a_folder_others_can_write_to_is_refused_with_its_path(tmp_path: Path) -> None:
    folder = tmp_path / "data"
    folder.mkdir()
    folder.chmod(0o777)
    with pytest.raises(PermissionError) as refused:
        ensure_private(folder)
    assert str(folder) in str(refused.value), "the sentence has to name the folder"
    assert mode_of(folder) == 0o777, "a folder others can write to is not ours to chmod"


@posix
def test_a_private_folder_is_left_alone(tmp_path: Path) -> None:
    folder = tmp_path / "data"
    folder.mkdir(mode=0o700)
    ensure_private(folder)
    assert mode_of(folder) == 0o700


@posix
def test_the_notes_store_tightens_the_folder_it_opens(tmp_path: Path) -> None:
    """The store itself, not only the helper: this is the path a person's notes take."""
    from drishti.app_notes import AppNotes

    folder = tmp_path / "data"
    folder.mkdir(mode=0o755)
    notes = AppNotes(folder / "notes.json")
    notes.add("Notepad", "sort by date")
    assert mode_of(folder) == 0o700, oct(mode_of(folder))
