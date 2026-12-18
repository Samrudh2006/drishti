"""Starting with the machine: the flag, the file it writes, and the installer's own task.

The point of this feature is that the chord works after a reboot without the person
remembering to launch anything, so what is worth testing is that the platform's own
mechanism ends up on disk with the right program in it, that turning it off really
removes it, and that the installer's optional task and the page that describes it agree.

Windows and macOS halves are skipped here with the reason rather than passing by
silence: neither mechanism can be exercised on this box.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from drishti.client import autostart
from drishti.client.__main__ import main

ROOT = Path(__file__).resolve().parents[1]
ISS = ROOT / "packaging" / "drishti-installer.iss"


@pytest.fixture()
def xdg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    return tmp_path


@pytest.mark.skipif(sys.platform == "darwin" or os.name == "nt", reason="this is the XDG autostart file")
def test_turning_it_on_writes_the_desktop_entry_the_desktop_reads(xdg: Path) -> None:
    assert autostart.is_enabled() is False
    assert autostart.enable() is True
    entry = xdg / "autostart" / "drishti.desktop"
    assert entry.exists()
    text = entry.read_text(encoding="utf-8")
    assert text.startswith("[Desktop Entry]")
    assert "Type=Application" in text
    assert "X-GNOME-Autostart-enabled=true" in text
    # The program it starts has to be the one that can open a panel: this client.
    exec_line = next(line for line in text.splitlines() if line.startswith("Exec="))
    assert "drishti.client" in exec_line
    assert autostart.is_enabled() is True


@pytest.mark.skipif(sys.platform == "darwin" or os.name == "nt", reason="this is the XDG autostart file")
def test_turning_it_off_removes_it_and_says_so(xdg: Path) -> None:
    assert autostart.enable() is True
    assert autostart.is_enabled() is True
    assert autostart.disable() is True
    assert autostart.is_enabled() is False
    assert not (xdg / "autostart" / "drishti.desktop").exists()
    # A second off is not an error: it is already off.
    assert autostart.disable() is True
    assert autostart.sentence() == "Drishti does not start when you sign in."


@pytest.mark.skipif(sys.platform == "darwin" or os.name == "nt", reason="this is the XDG autostart file")
def test_the_flag_is_the_way_a_person_changes_it(xdg: Path) -> None:
    assert main(["--autostart", "on"]) == 0
    assert autostart.is_enabled() is True
    assert main(["--autostart", "status"]) == 0
    assert main(["--autostart", "off"]) == 0
    assert autostart.is_enabled() is False


def test_the_installer_offers_it_unchecked_and_takes_it_away_on_uninstall() -> None:
    text = ISS.read_text(encoding="utf-8")
    task = next(line for line in text.splitlines() if line.startswith('Name: "autostart"'))
    assert "unchecked" in task
    entry = next(line for line in text.splitlines() if line.startswith("Root: HKCU") and "Run" in line)
    assert "Tasks: autostart" in entry
    assert "uninsdeletevalue" in entry
    # And the page that lists what the installer does must not claim otherwise.
    assert "unless you tick the startup box" in text


@pytest.mark.skipif(sys.platform != "darwin", reason="a LaunchAgent is only read by macOS")
def test_the_mac_launch_agent_is_a_launch_agent() -> None:
    text = autostart.plist()
    assert "<key>RunAtLoad</key>" in text
    assert autostart.LABEL in text
