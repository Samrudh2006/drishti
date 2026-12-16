"""`drishti capture-probe` says what the ladder can do on this machine."""

from __future__ import annotations

import json
import sys

import pytest

from drishti.cli import main


def test_probe_reports_every_rung(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["capture-probe"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert [r["name"] for r in out["rungs"]] == ["printwindow", "bitblt", "dxgi", "mss"]
    assert out["current"] == "printwindow"


def test_probe_grab_fails_loudly_when_no_rung_can_see_a_screen(capsys: pytest.CaptureFixture[str]) -> None:
    if sys.platform == "win32":
        pytest.skip("a Windows box does have a screen")
    assert main(["capture-probe", "--grab"]) == 1
    out = capsys.readouterr().out
    assert out.startswith("no usable frame:")
    for rung in ("printwindow", "bitblt", "dxgi", "mss"):
        assert f"{rung}:" in out
