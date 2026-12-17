"""The licence and the notices travel with the copy, and the copy can show them.

MIT requires the notice in every copy distributed, and the shipped exe is one: it
bundles the vendored brain for its protocol types. The files go into the bundle and
`--licence` reads them back out of it, so the obligation is met by the artefact
rather than by the repository next to it.
"""

from __future__ import annotations

from pathlib import Path

from drishti.client import notices


def test_the_notices_are_read_from_the_repository_beside_the_code() -> None:
    body = notices.text()
    assert "MIT License" in body
    assert "Copyright (c) 2026 Samrudh Dwivedula" in body
    assert "Permission is hereby granted" in body
    assert all(path.is_file() for path in notices.paths())


def test_a_build_that_lost_the_files_says_so_rather_than_printing_nothing(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(notices, "folder", lambda: tmp_path)
    body = notices.text()
    assert "LICENSE: not found in this build" in body
    assert "NOTICE: not found in this build" in body
    assert notices.show() == 1


def test_the_bundled_folder_is_where_the_frozen_build_puts_it(monkeypatch, tmp_path: Path) -> None:
    """PyInstaller unpacks datas under sys._MEIPASS, and the spec puts them in drishti/."""
    monkeypatch.setattr(notices.sys, "_MEIPASS", str(tmp_path), raising=False)
    assert notices.folder() == tmp_path / "drishti"
