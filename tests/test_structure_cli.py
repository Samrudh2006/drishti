"""`drishti elements` renders a dumped tree and checks an action against it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from drishti.cli import main


def write_tree(tmp_path: Path) -> Path:
    tree = {
        "elements": [
            {"eid": "btn-save", "role": "button", "name": "Save", "rect": [10.0, 20, 80, 30]},
            {"eid": "edit-search", "role": "edit", "name": "Search", "value": "rock"},
        ]
    }
    path = tmp_path / "tree.json"
    path.write_text(json.dumps(tree), encoding="utf-8")
    return path


def test_a_dumped_tree_renders(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["elements", "--from-json", str(write_tree(tmp_path))]) == 0
    out = capsys.readouterr().out
    assert '[1] button "Save" (click)' in out
    assert "# 2 elements, 2 actionable" in out


def test_an_action_that_fits_is_confirmed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["elements", "--from-json", str(write_tree(tmp_path)), "--action", "click(1)"]) == 0
    assert "would act on btn-save: Save" in capsys.readouterr().out


def test_an_action_that_does_not_fit_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["elements", "--from-json", str(write_tree(tmp_path)), "--action", 'type(1, "x")']) == 1
    assert "refused:" in capsys.readouterr().out


def test_no_tree_is_asked_for_rather_than_guessed(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["elements"]) == 2
    assert "nothing to read" in capsys.readouterr().out


def test_a_broken_tree_says_why(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert main(["elements", "--from-json", str(bad)]) == 1
    assert "could not read" in capsys.readouterr().out


def test_dump_says_so_when_uia_is_not_here(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    import sys

    if sys.platform == "win32":
        pytest.skip("a Windows box may have UI Automation")
    target = tmp_path / "live.json"
    assert main(["elements", "--dump", str(target)]) == 1
    assert "UI Automation is not available here" in capsys.readouterr().out
    assert not target.exists()
