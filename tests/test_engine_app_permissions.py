"""A level belongs to one app, and an app nobody has set gets the safe one.

The two claims that matter, each with a test that fails if the store is careless: a
level set for one app never reaches another, and a file that cannot be read is not a
file that says "free".
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drishti.engine import appperms
from drishti.engine.appperms import AppPermissions, AppPermissionsError


def store(tmp_path: Path) -> AppPermissions:
    return AppPermissions.in_data_dir(tmp_path)


def test_an_app_nobody_has_set_gets_the_safe_default(tmp_path: Path) -> None:
    assert store(tmp_path).level("Notepad") == appperms.CONFIRM
    assert appperms.DEFAULT == appperms.CONFIRM


def test_a_level_is_kept_and_read_back(tmp_path: Path) -> None:
    s = store(tmp_path)
    assert s.set("Chrome", "read_only") == ("Chrome", "read_only")
    assert s.level("Chrome") == appperms.READ_ONLY
    assert AppPermissions(s.path).level("Chrome") == appperms.READ_ONLY  # on disk, not in memory


def test_one_apps_level_does_not_reach_another(tmp_path: Path) -> None:
    s = store(tmp_path)
    s.set("Chrome", "read_only")
    assert s.level("Chrome") == appperms.READ_ONLY
    assert s.level("Notepad") == appperms.CONFIRM
    assert s.level("Chrome Remote Desktop") == appperms.CONFIRM  # a name that starts the same


def test_a_name_is_the_app_however_it_is_written(tmp_path: Path) -> None:
    s = store(tmp_path)
    s.set("notepad.exe", "free")
    for name in ("Notepad", "NOTEPAD", "C:\\Windows\\notepad.exe", "/usr/bin/Notepad"):
        assert s.level(name) == appperms.FREE, name


def test_a_broken_file_answers_the_default_not_the_loosest_level(tmp_path: Path) -> None:
    path = tmp_path / appperms.FILE_NAME
    path.write_text('{"version": 1, "apps": {"Chrome": "free"', encoding="utf-8")  # cut off mid-file
    s = AppPermissions(path)
    assert s.level("Chrome") == appperms.CONFIRM
    assert s.rows() == {}


def test_a_level_this_build_does_not_know_is_dropped(tmp_path: Path) -> None:
    path = tmp_path / appperms.FILE_NAME
    path.write_text('{"version": 1, "apps": {"Chrome": "anything_i_like"}}', encoding="utf-8")
    assert AppPermissions(path).level("Chrome") == appperms.CONFIRM


def test_a_level_this_build_does_not_know_is_refused_when_set(tmp_path: Path) -> None:
    with pytest.raises(AppPermissionsError):
        store(tmp_path).set("Chrome", "sudo")


def test_a_wildcard_is_just_an_app_name_and_not_a_rule(tmp_path: Path) -> None:
    """There is no "all apps" row: a row that looks like one covers a name, nothing more."""
    s = store(tmp_path)
    s.set("*", "read_only")
    assert s.level("*") == appperms.READ_ONLY
    assert s.level("Chrome") == appperms.CONFIRM


def test_clearing_puts_an_app_back_to_the_default(tmp_path: Path) -> None:
    s = store(tmp_path)
    s.set("Chrome", "read_only")
    assert s.clear("Chrome") == "Chrome"
    assert s.level("Chrome") == appperms.CONFIRM
    assert s.clear("Chrome") is None


def test_clearing_everything_leaves_every_app_at_the_default(tmp_path: Path) -> None:
    s = store(tmp_path)
    s.set("Chrome", "free")
    s.set("Notepad", "read_only")
    s.clear_all()
    assert s.rows() == {}
    assert s.level("Chrome") == appperms.CONFIRM


def test_setting_the_same_app_twice_keeps_one_row(tmp_path: Path) -> None:
    s = store(tmp_path)
    s.set("Chrome", "free")
    s.set("chrome.exe", "read_only")
    assert list(s.rows()) == ["Chrome"]
    assert s.level("Chrome") == appperms.READ_ONLY
