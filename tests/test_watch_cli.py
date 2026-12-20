"""The `drishti watch` command: argument handling, the refusal, and a real folder watch.

The screen half of a watch needs Windows and is proved there; what runs here is the
argument handling, the refusal on a machine that cannot read a screen, and the folder
watch, which is a real watch on any desktop.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from drishti import cli


def test_a_folder_watch_fires_for_a_file_that_arrives(tmp_path: Path) -> None:
    """The file arrives after the watch has said it is watching, not after a guess.

    This used to write the file from a thread that slept 0.2 s, which assumed the
    command starts watching within 200 ms. On the linux 3.11 runner it does not: job
    156015516562 failed with "report.csv was already there when I started watching",
    which is the product being right and the test measuring the machine. Waiting for
    the line the command prints when it starts watching is the readiness signal, so
    this says the same thing on a fast box and a slow one.
    """
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "drishti",
            "watch",
            "report",
            "--file",
            str(tmp_path),
            "--interval",
            "0.01",
            "--confirm",
            "0",
            "--timeout",
            "20",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    printed: list[str] = []
    try:
        assert process.stdout is not None
        for line in process.stdout:
            printed.append(line)
            if "watching for" in line:
                (tmp_path / "report.csv").write_text("a,b\n", encoding="utf-8")
                break
        rest, _ = process.communicate(timeout=60)
        printed.append(rest)
    finally:
        if process.poll() is None:
            process.kill()
    out = "".join(printed)
    assert "watching for" in out, f"the command never said it was watching: {out}"
    assert process.returncode == 0, out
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
