"""The probe answers one question, and it has to be able to answer no.

A probe that can only report "a dump appeared" is not a measurement: the shard's crashes
produced no dump at all, and the only way to know whether that is the runner or the fault is
a probe that says so plainly when the folder stays empty.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def _module():
    path = Path(__file__).resolve().parents[1] / "scripts" / "ci" / "dump_probe.py"
    spec = importlib.util.spec_from_file_location("dump_probe_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_no_dump_is_reported_as_no_dump(tmp_path: Path, capsys) -> None:
    module = _module()

    assert module.main(["--check", str(tmp_path), "--wait", "0.2"]) == 1

    said = capsys.readouterr().out
    assert "no dump" in said
    assert "says nothing about whether there was a native frame" in said


def test_a_dump_is_found_and_named(tmp_path: Path, capsys) -> None:
    module = _module()
    (tmp_path / "python.exe.1234.dmp").write_bytes(b"dump")

    assert module.main(["--check", str(tmp_path), "--wait", "0.2"]) == 0
    assert "python.exe.1234.dmp" in capsys.readouterr().out


def test_the_probe_refuses_to_pretend_off_windows(monkeypatch, capsys) -> None:
    module = _module()
    monkeypatch.setattr(sys, "platform", "linux")

    assert module.main(["--die"]) == 2
    assert "needs Windows" in capsys.readouterr().out
