"""The folder the control file lives in is private, on Windows as well as on POSIX.

That folder holds `control-<port>.json`, which carries the port and the token a client
drives the brain with. On POSIX it has gone through `ensure_private` for a while - owner
only, tightened when it is ours and only readable by others, refused when it is somebody
else's or writable by others. On Windows it was a plain `mkdir`: the folder kept the DACL
it inherited from the profile directory, nothing checked it, and nothing re-tightened it.

Windows has no POSIX mode, so the same rule is kept in Windows' vocabulary: the DACL may
grant only the person running the program, plus SYSTEM and Administrators. The check runs
on every call, so a folder created earlier under an inherited DACL is tightened the first
time the program runs against it, and a folder that cannot be made private is refused by
name rather than used with a readable token.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from drishti.private_dir import PRIVATE, ensure_private


def test_a_folder_others_can_write_to_is_refused(tmp_path: Path) -> None:
    if os.name == "nt":
        pytest.skip("POSIX modes are the subject here")
    loose = tmp_path / "shared"
    loose.mkdir()
    loose.chmod(0o777)
    with pytest.raises(PermissionError) as refused:
        ensure_private(loose)
    assert str(loose) in str(refused.value), "the refusal must name the path"


def test_a_folder_that_is_ours_and_only_readable_is_tightened(tmp_path: Path) -> None:
    if os.name == "nt":
        pytest.skip("POSIX modes are the subject here")
    older = tmp_path / "older"
    older.mkdir()
    older.chmod(0o755)
    ensure_private(older)
    assert stat.S_IMODE(older.stat().st_mode) == PRIVATE


def test_a_fresh_folder_is_created_private(tmp_path: Path) -> None:
    if os.name == "nt":
        pytest.skip("POSIX modes are the subject here")
    made = tmp_path / "made"
    ensure_private(made)
    assert stat.S_IMODE(made.stat().st_mode) == PRIVATE


@pytest.mark.skipif(os.name != "nt", reason="the DACL is the subject here, and only Windows has one")
def test_the_windows_dacl_is_tightened_and_then_holds(tmp_path: Path) -> None:
    """A folder made under the profile's inherited DACL becomes private, and stays so."""
    from drishti.private_dir import _windows_is_private

    folder = tmp_path / "control"
    folder.mkdir()
    # A fresh folder under the profile inherits its DACL, which is not a grant this
    # program made and is not private by this rule.
    assert _windows_is_private(folder) is False, "a freshly inherited DACL should not read as private"
    ensure_private(folder)
    assert _windows_is_private(folder) is True, "the folder was not made private"
    # Running again is a no-op rather than a second rewrite.
    ensure_private(folder)
    assert _windows_is_private(folder) is True


@pytest.mark.skipif(os.name != "nt", reason="the control file is a Windows path here")
def test_the_control_folder_goes_through_the_same_rule(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`socket_path` must not create the control folder by hand on Windows."""
    from drishti.server import socket_path

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    made = socket_path(7)
    assert made.name == "control-7.json"
    from drishti.private_dir import _windows_is_private

    assert _windows_is_private(home / ".drishti") is True, "the control folder was created without being made private"
