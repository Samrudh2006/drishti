"""An upgrade must not replace the files of a program that is running.

The installer is Inno Setup, and the only question it can ask about a running program is
whether a named mutex is open. So the client and the brain both create one, and the
installer refuses while it is held. Two halves of one guard, in two languages, in two
files: these tests are the seam between them.

What they can and cannot prove on this machine: the name in `instance.py` and the name in
`drishti-installer.iss` are the same string, the installer declares that it refuses, and
both Drishti programs create the name. Whether Windows actually creates it is not
provable here - a named mutex is a Windows object - so the Windows run's own line
(`installer mutex: held`, from `--self-test`) is the evidence for that half, and this
file does not pretend otherwise.
"""

from __future__ import annotations

import inspect
import os
import re
from pathlib import Path

import pytest

from drishti.client import instance

ROOT = Path(__file__).resolve().parents[1]
ISS = ROOT / "packaging" / "drishti-installer.iss"


def _iss() -> str:
    return ISS.read_text(encoding="utf-8")


def test_the_installer_and_the_program_name_the_same_mutex() -> None:
    """A guard whose two halves name different things never fires."""
    match = re.search(r'^#define\s+InstallerMutex\s+"([^"]+)"', _iss(), re.MULTILINE)
    assert match is not None, "the installer script declares no InstallerMutex"
    assert match.group(1) == instance.INSTALLER_MUTEX


def test_the_installer_checks_it_and_refuses_rather_than_closing_the_brain() -> None:
    text = _iss()
    assert "AppMutex={#InstallerMutex}" in text
    # Inno's Restart Manager would close the brain and restart it with no arguments.
    assert "CloseApplications=no" in text
    assert "RestartApplications=no" in text
    # And the refusal is in [Code], where a silent install is decided too.
    assert "CheckForMutexes('{#InstallerMutex}')" in text
    code = text[text.index("[Code]") :]
    assert "Result := False" in code


def test_the_client_creates_it_when_it_takes_the_single_instance_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    """`acquire` is the one place a client decides it is running, so the name is made there."""
    seen: list[bool] = []
    monkeypatch.setattr(instance, "hold_installer_mutex", lambda: seen.append(True) or True)
    instance.release()
    assert instance.acquire() is True
    try:
        assert seen == [True]
    finally:
        instance.release()


def test_the_brain_creates_it_before_it_serves() -> None:
    """A brain can run with no client, and the brain is the file an upgrade replaces."""
    from drishti import cli

    source = inspect.getsource(cli.cmd_serve)
    assert "hold_installer_mutex()" in source


@pytest.mark.skipif(os.name == "nt", reason="this is the answer on a platform with no named mutex")
def test_elsewhere_it_is_a_no_op_that_does_not_raise() -> None:
    """A machine without the object must still start; False is the honest answer."""
    assert instance.hold_installer_mutex() is False
