"""Every UI Automation call the walk makes leaves a line, not just the enumeration.

Shard 4 died with 0xc0000005 and the breadcrumb's last line came from a different process:
99 lines, all `GetChildren`, all `pid=6696`, while the journal's only pid was 6784 and its
last event was a passing teardown. That is possible only because the walk calls UI Automation
in places that wrote nothing - the property reads on every element, and the cached-children
call - so a fault there left the file ending on whatever some earlier walk had written.

These tests hold that: the property read is breadcrumbed, the cached children call is
breadcrumbed, and a walk that dies in either of them says so in its own process's words.
"""

from __future__ import annotations

import os
from pathlib import Path

from drishti.structure import uia_win


def _breadcrumbed(tmp_path: Path, monkeypatch) -> Path:
    path = tmp_path / "crumb.log"
    monkeypatch.setenv(uia_win.BREADCRUMB_ENV, str(path))
    return path


class Control:
    """A control that answers every property the walk asks for, and nothing else."""

    ControlTypeName = "ButtonControl"
    Name = "Save"
    AutomationId = "buttonSave"
    IsEnabled = True
    IsOffscreen = False
    IsPassword = False

    def GetChildren(self) -> list[object]:
        return []

    def GetCachedChildren(self) -> list[object]:
        return []


def test_a_property_read_leaves_a_line_before_it_can_fault(tmp_path: Path, monkeypatch) -> None:
    path = _breadcrumbed(tmp_path, monkeypatch)
    reader = uia_win.UiaReader(auto=None, cache=False)

    element = reader._element(Control(), 1)

    assert element is not None
    said = path.read_text(encoding="utf-8")
    assert f"pid={os.getpid()}" in said
    assert "properties Control" in said, said
    # The line is written before the reads, so a run that died here ends on this line and
    # it carries the pid of the process that died.
    assert said.strip().splitlines()[-1].split(" ", 2)[-1] == "properties Control", said


def test_the_cached_children_call_is_breadcrumbed_too(tmp_path: Path, monkeypatch) -> None:
    path = _breadcrumbed(tmp_path, monkeypatch)
    reader = uia_win.UiaReader(auto=None, cache=True)
    reader.cached_read = True

    assert reader._children(Control()) == []

    said = path.read_text(encoding="utf-8")
    assert "GetCachedChildren Control" in said, said
    assert f"pid={os.getpid()}" in said


def test_the_live_children_call_is_still_breadcrumbed(tmp_path: Path, monkeypatch) -> None:
    path = _breadcrumbed(tmp_path, monkeypatch)
    reader = uia_win.UiaReader(auto=None, cache=False)

    assert reader._children(Control()) == []

    assert "GetChildren Control" in path.read_text(encoding="utf-8")
