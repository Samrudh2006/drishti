"""The `drishti watch` command: argument handling, the refusal, and a real folder watch.

The screen half of a watch needs Windows and is proved there; what runs here is the
argument handling, the refusal on a machine that cannot read a screen, and the folder
watch, which is a real watch on any desktop.
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import pytest

from drishti import cli


def test_a_folder_watch_fires_for_a_file_that_arrives(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def arrive() -> None:
        time.sleep(0.2)
        (tmp_path / "report.csv").write_text("a,b\n", encoding="utf-8")

    threading.Thread(target=arrive, daemon=True).start()
    code = cli.main(
        ["watch", "report", "--file", str(tmp_path), "--interval", "0.01", "--confirm", "0", "--timeout", "5"]
    )
    out = capsys.readouterr().out
    assert code == 0, out
    assert "watching for" in out
    assert "appeared" in out


def test_a_watch_with_nothing_to_watch_for_says_so(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["watch"]) == 2
    assert "nothing to watch for" in capsys.readouterr().out


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="this asserts the refusal a machine without a screen reader gives; on Windows the watch would run",
)
def test_watching_the_screen_off_windows_refuses_instead_of_silently_timing_out(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["watch", "download complete"]) == 2
    out = capsys.readouterr().out
    assert "needs Windows" in out
    assert "--file" in out
