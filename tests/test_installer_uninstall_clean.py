"""The Inno Setup uninstaller must clean up its own directories and fail loudly on survivors."""

from __future__ import annotations

from pathlib import Path

ISS = Path(__file__).resolve().parents[1] / "packaging" / "drishti-installer.iss"


def _text() -> str:
    return ISS.read_text(encoding="utf-8")


def test_uninstall_delete_covers_install_subdirs_and_empty_data_dirs() -> None:
    text = _text()
    required = [
        'Type: files; Name: "{app}\\uninstall-data-choice.txt"',
        'Type: files; Name: "{localappdata}\\{#AppName}\\installed-at"',
        'Type: filesandordirs; Name: "{app}\\drishti"',
        'Type: dirifempty; Name: "{app}"',
        'Type: dirifempty; Name: "{userappdata}\\{#AppName}"',
        'Type: dirifempty; Name: "{localappdata}\\{#AppName}"',
    ]
    missing = [line for line in required if line not in text]
    assert not missing, "missing [UninstallDelete] entries:\n" + "\n".join(missing)


def test_post_uninstall_verifies_removal_and_fails_loudly() -> None:
    text = _text()
    assert "usPostUninstall" in text, "CurUninstallStepChanged does not verify cleanup in usPostUninstall"
    assert "RaiseException" in text, "uninstaller does not fail loudly when directories survive"
    assert "uninstall-data-choice.txt" in text and "LoadStringFromFile" in text, (
        "uninstaller does not read recorded uninstall-data-choice.txt"
    )
