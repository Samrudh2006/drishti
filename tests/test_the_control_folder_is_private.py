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


# --- what the DACL is allowed to hold -----------------------------------------
#
# These run anywhere: the Windows calls that read a DACL are replaced by their answer,
# and the rule is what is being tested. The folder on the shipped-interpreter runner
# held OWNER RIGHTS (S-1-3-4) and the check refused it, 194 times, on a folder nobody
# else could write to. OWNER RIGHTS is not a person: it grants what it names to the
# object's OWNER. It is this user's rights only when the owner is this user.

_ME = "S-1-5-21-1111111111-2222222222-3333333333-1001"
_OTHER = "S-1-5-21-9999999999-8888888888-7777777777-1001"


def _verdict(monkeypatch: pytest.MonkeyPatch, sids: list[str], owner: str, protected: bool = True) -> bool:
    from drishti import private_dir

    monkeypatch.setattr(private_dir, "_windows_dacl", lambda _path: (sids, protected, owner))
    monkeypatch.setattr(private_dir, "_windows_user_sid", lambda: _ME)
    return private_dir._windows_is_private(Path("C:/data"))


def test_a_dacl_of_just_this_user_and_the_machine_is_private(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _verdict(monkeypatch, [_ME, "S-1-5-18", "S-1-5-32-544"], _ME) is True


def test_owner_rights_is_the_owner_and_passes_when_the_owner_is_this_user(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _verdict(monkeypatch, ["S-1-3-4", "S-1-5-18", _ME, "S-1-5-32-544"], _ME) is True


def test_owner_rights_under_a_stranger_owner_is_a_stranger(monkeypatch: pytest.MonkeyPatch) -> None:
    # S-1-3-4 grants what it names to whoever owns the folder. That is not this user.
    assert _verdict(monkeypatch, ["S-1-3-4", "S-1-5-18", _OTHER, "S-1-5-32-544"], _OTHER) is False


def test_owner_rights_under_an_administrators_owner_is_private(monkeypatch: pytest.MonkeyPatch) -> None:
    # What the runner's temp folders look like: the owner is Administrators, which this
    # folder is already allowed to grant, so OWNER RIGHTS adds nobody.
    assert _verdict(monkeypatch, ["S-1-3-4", "S-1-5-18", _ME, "S-1-5-32-544"], "S-1-5-32-544") is True


def test_a_stranger_in_the_dacl_is_still_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _verdict(monkeypatch, [_ME, "S-1-5-18", "S-1-5-32-544", _OTHER], _ME) is False


def test_an_inherited_dacl_is_still_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _verdict(monkeypatch, [_ME, "S-1-5-18", "S-1-5-32-544"], _ME, protected=False) is False


def test_everyone_in_the_dacl_is_still_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _verdict(monkeypatch, [_ME, "S-1-1-0", "S-1-5-18", "S-1-5-32-544"], _ME) is False


def test_a_folder_owned_by_a_stranger_is_not_private(monkeypatch: pytest.MonkeyPatch) -> None:
    """A clean DACL is not enough: the owner can replace it whenever they like."""
    assert _verdict(monkeypatch, [_ME, "S-1-5-18", "S-1-5-32-544"], _OTHER) is False


def test_a_folder_owned_by_trusted_installer_is_private(monkeypatch: pytest.MonkeyPatch) -> None:
    trusted_installer = "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464"
    assert _verdict(monkeypatch, [_ME, "S-1-5-18", "S-1-5-32-544"], trusted_installer) is True


def test_a_folder_whose_owner_could_not_be_read_is_not_private(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _verdict(monkeypatch, [_ME, "S-1-5-18", "S-1-5-32-544"], "") is False
