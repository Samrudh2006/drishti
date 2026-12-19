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


def uia_is_here() -> bool:
    """Whether this machine can actually read UI Automation.

    The test below asserts what `elements --dump` says when it cannot. That is a
    fact about the package being installed, not about the OS: a Windows box
    without the `uia` extra says the same thing a Linux box does, and CI's
    Windows runner installs `.[dev]`, not `[uia]`.
    """
    try:
        import uiautomation  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        return False
    return True


def test_an_import_that_fails_for_another_reason_is_not_a_missing_package(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A package that is absent and one that raises on import are different conditions.

    On the `windows` job, where `.[dev,uia]` is installed, `find_spec` found the package and
    `uia_is_here()` said no - so the import raised something other than ImportError and the
    old `except Exception: return False` reported an installed-and-broken package as absent.
    The likely cause is COM: `comtypes` initialises an STA, and a thread already in an MTA
    gets `RPC_E_CHANGED_MODE`. Swallowing that hides the one fact that would explain why the
    library imports inside the helper process and not inside pytest.
    """
    import builtins

    real = builtins.__import__

    def fake(name: str, *args: object, **kwargs: object) -> object:
        if name == "uiautomation":
            raise OSError("[WinError -2147417850] RPC_E_CHANGED_MODE")
        return real(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake)
    with pytest.raises(OSError, match="RPC_E_CHANGED_MODE"):
        uia_is_here()


def test_the_uia_probe_asks_about_the_package_not_the_platform() -> None:
    """The whole point of the probe: a Windows runner without the extra is in the
    same position as any other machine without it."""
    import importlib.util

    assert uia_is_here() is (importlib.util.find_spec("uiautomation") is not None)


def test_dump_says_so_when_uia_is_not_here(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    if uia_is_here():
        pytest.skip("this machine can read UI Automation, so there is no unavailable message to check")
    target = tmp_path / "live.json"
    assert main(["elements", "--dump", str(target)]) == 1
    assert "UI Automation is not available here" in capsys.readouterr().out
    assert not target.exists()
