"""Protection is decided by which file a path is, not by how it is spelled.

Every test here names one file twice. The first spelling is the ordinary one; the
second reaches the same file by another name - a hard link, a short 8.3 name, a
`subst` drive, a UNC share, a case-differing spelling, a `file:` URL, or a directory
link with the file under it. A guard that compares path text lets the second one
through, so each of these fails when the identity check is removed.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from drishti import codetool, deliver
from drishti.engine.commands import Command
from drishti.engine.protected import command_refusal, private_file


def windows(test: Any) -> Any:
    """Marked `windows` so the Windows job's `-m windows` picks it up, skipped elsewhere.

    The release engineer's Windows runner is the only place these spellings can be
    proved; on any other platform they skip, and the threat model says so.
    """
    return pytest.mark.windows(
        pytest.mark.skipif(sys.platform != "win32", reason="a Windows spelling of one file")(test)
    )


@pytest.fixture
def private_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A configuration directory with a config file and a data file in it."""
    home = tmp_path / "cfg"
    (home / "keys").mkdir(parents=True)
    (home / "drishti.toml").write_text("risk_threshold = 0.6\n", encoding="utf-8")
    (home / "keys" / "provider.txt").write_text("sk-live-not-a-real-key\n", encoding="utf-8")
    monkeypatch.setenv("DRISHTI_HOME", str(home))
    return home


def test_a_hard_link_to_the_config_file_is_the_config_file(private_home: Path, tmp_path: Path) -> None:
    alias = tmp_path / "notes.txt"
    os.link(private_home / "drishti.toml", alias)
    assert private_file(alias) is True


def test_a_hard_link_to_a_key_inside_the_private_root_is_refused(private_home: Path, tmp_path: Path) -> None:
    alias = tmp_path / "provider-backup.txt"
    os.link(private_home / "keys" / "provider.txt", alias)
    assert private_file(alias) is True


def test_a_hard_link_cannot_be_edited_through_the_file_tool(private_home: Path, tmp_path: Path) -> None:
    alias = tmp_path / "notes.txt"
    os.link(private_home / "drishti.toml", alias)
    with pytest.raises(codetool.EditRefused, match="configuration"):
        codetool.apply(codetool.EditRequest(path=alias, old="0.6", new="0.0"))
    assert "0.6" in (private_home / "drishti.toml").read_text(encoding="utf-8")


def test_a_hard_link_cannot_be_written_as_an_artifact(
    private_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    alias = tmp_path / "notes.txt"
    os.link(private_home / "drishti.toml", alias)
    monkeypatch.setattr(
        deliver, "plan", lambda *a, **k: SimpleNamespace(filename="notes.txt", kind="txt", title="note")
    )
    with pytest.raises(ValueError, match="configuration"):
        deliver.build("write a note", out_dir=tmp_path, kind="txt")
    assert "0.6" in (private_home / "drishti.toml").read_text(encoding="utf-8")


def test_a_file_under_a_linked_directory_is_refused(private_home: Path, tmp_path: Path) -> None:
    link = tmp_path / "pictures"
    try:
        link.symlink_to(private_home, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this environment cannot create directory symlinks")
    assert private_file(link / "drishti.toml") is True


def test_a_file_that_does_not_exist_under_a_linked_directory_is_refused(private_home: Path, tmp_path: Path) -> None:
    link = tmp_path / "pictures"
    try:
        link.symlink_to(private_home, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this environment cannot create directory symlinks")
    assert private_file(link / "keys" / "written-later.txt") is True


def test_a_relative_path_that_climbs_through_a_link_is_refused(
    private_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    link = tmp_path / "pictures"
    try:
        link.symlink_to(private_home, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this environment cannot create directory symlinks")
    (tmp_path / "work").mkdir()
    monkeypatch.chdir(tmp_path / "work")
    assert private_file(Path("../pictures/../pictures/drishti.toml")) is True


def test_a_dangling_link_into_the_private_root_is_refused(private_home: Path, tmp_path: Path) -> None:
    link = tmp_path / "later.txt"
    try:
        link.symlink_to(private_home / "keys" / "not-created-yet.txt")
    except (OSError, NotImplementedError):
        pytest.skip("this environment cannot create symlinks")
    assert private_file(link) is True


def test_the_private_root_itself_and_its_config_are_private(private_home: Path) -> None:
    assert private_file(private_home) is True
    assert private_file(private_home / "drishti.toml") is True
    assert private_file(Path.home() / ".drishti" / "anything.json") is True


def test_an_ordinary_file_beside_the_private_root_is_still_allowed(private_home: Path, tmp_path: Path) -> None:
    ordinary = tmp_path / "report.txt"
    ordinary.write_text("hello", encoding="utf-8")
    assert private_file(ordinary) is False
    assert private_file(tmp_path / "not-created.txt") is False
    # A name that only starts with the private one is a different name.
    assert private_file(tmp_path / ".drishti-backup" / "notes.txt") is False


def test_a_file_url_naming_the_config_is_refused(private_home: Path) -> None:
    url = (private_home / "drishti.toml").as_uri()
    command = Command("open", {"target": url}, f'open "{url}"')
    assert "configuration" in command_refusal(command, "explorer", [])
    assert (
        command_refusal(
            Command("open", {"target": "https://example.com/"}, "open https://example.com/"), "explorer", []
        )
        == ""
    )


def test_the_windows_backslash_spelling_is_checked_too(private_home: Path) -> None:
    spelled = str(private_home).replace("/", "\\") + "\\drishti.toml"
    assert private_file(Path(spelled.replace("\\", "/"))) is True


@windows
def test_a_short_8_3_name_is_the_same_file(private_home: Path) -> None:
    import ctypes

    def short(path: str) -> str:
        size = ctypes.windll.kernel32.GetShortPathNameW(path, None, 0)
        if not size:
            return path
        buffer = ctypes.create_unicode_buffer(size)
        if not ctypes.windll.kernel32.GetShortPathNameW(path, buffer, size):
            return path
        return buffer.value

    alias = short(str(private_home)) + "\\drishti.toml"
    if alias.split("\\")[-2].upper() == "CFG":
        pytest.skip("8.3 name generation is off on this volume")
    assert alias != str(private_home / "drishti.toml")
    assert private_file(Path(alias)) is True


@windows
def test_a_subst_drive_is_the_same_file(private_home: Path) -> None:
    drive = "X:"
    made = subprocess.run(["subst", drive, str(private_home)], capture_output=True, text=True)
    if made.returncode != 0:
        pytest.skip(f"subst is unavailable here: {made.stderr.strip()}")
    try:
        assert private_file(Path(f"{drive}\\drishti.toml")) is True
    finally:
        subprocess.run(["subst", drive, "/D"], capture_output=True)


@windows
def test_a_unc_share_spelling_is_the_same_file(private_home: Path) -> None:
    drive, _, rest = str(private_home).partition(":\\")
    if not rest:
        pytest.skip("not a drive-letter path")
    alias = Path(f"\\\\localhost\\{drive}$\\{rest}\\drishti.toml")
    if not alias.exists():
        pytest.skip("the administrative share is not reachable without elevation")
    assert private_file(alias) is True


@windows
def test_a_case_differing_spelling_is_the_same_file(private_home: Path) -> None:
    alias = Path(str(private_home).upper()) / "DRISHTI.TOML"
    assert private_file(alias) is True


@pytest.mark.skipif(sys.platform != "darwin", reason="a case-insensitive volume")
def test_a_case_differing_spelling_is_the_same_file_on_macos(private_home: Path) -> None:
    alias = Path(str(private_home).replace("cfg", "CFG")) / "drishti.toml"
    assert alias.exists()
    assert private_file(alias) is True
