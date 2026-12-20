"""The two Windows scripts must agree about the client, and about what it needs.

Both defects these pin were sentences that named the wrong thing:

* `install.bat` installed `-e .`, so the Windows element reader (`uiautomation`, the
  `uia` extra) was never installed, and the first thing a person then met was
  "install the 'uia' extra" - from the script whose job was to install what the
  documented path needs.
* `run.bat` looked for `drishti-client.exe` beside itself, while `install.bat` runs the
  release's installer, which puts the client in `%LOCALAPPDATA%\\Programs\\Drishti`
  (`packaging/drishti-installer.iss`, `DefaultDirName={localappdata}\\Programs\\{#AppName}`).
  A person who had just installed successfully was told "The Drishti client is not
  here. Run install.bat first."

The shared definition is `scripts/client-location.bat`; these tests fail if either
script stops using it, and if the folder it names and the installer's own folder stop
agreeing.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _text(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8", errors="replace")


def test_install_bat_installs_the_uia_extra() -> None:
    """The documented install must install the reader the documented path needs."""
    install = _text("install.bat")
    assert 'pip install -e ".[uia]"' in install
    assert "pip install -e . --quiet" not in install


def test_both_scripts_use_the_one_definition() -> None:
    """Neither script may carry its own idea of where the client is."""
    for name in ("install.bat", "run.bat"):
        assert "scripts\\client-location.bat" in _text(name), name


def test_run_bat_does_not_send_a_person_to_redo_the_install() -> None:
    """The old sentence named the wrong cause; it must not come back."""
    run = _text("run.bat")
    assert "The Drishti client is not here. Run install.bat first." not in run
    assert "DRISHTI_CLIENT_EXE" in run
    # A checkout with no downloaded client is a normal state, and the Python client
    # needs no exe at all, so the message must name that way forward too.
    assert "python -m drishti.client" in run


def test_the_folder_matches_the_installer() -> None:
    """The drift guard: the installer and the shared file name the same place."""
    iss = _text(Path("packaging") / "drishti-installer.iss")
    app = re.search(r'#define AppName "([^"]+)"', iss)
    exe = re.search(r'#define AppExe "([^"]+)"', iss)
    assert app and exe, "the installer script no longer defines AppName and AppExe"
    assert "DefaultDirName={localappdata}\\Programs\\{#AppName}" in iss
    shared = _text(Path("scripts") / "client-location.bat")
    assert f"%LOCALAPPDATA%\\Programs\\{app.group(1)}" in shared
    assert f"%DRISHTI_CLIENT_DIR%\\{exe.group(1)}" in shared
