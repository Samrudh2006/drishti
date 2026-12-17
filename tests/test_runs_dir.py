"""The run log lives in Drishti's data folder, not beside whatever directory started it.

The default used to be the bare string "runs", which is a path relative to the process's
working directory. From a terminal that put the log where the person was standing, which
is harmless. An installed client is started from a shortcut, and there the same default is
either a permission failure inside Program Files or a folder nobody will ever find and the
uninstaller has never heard of. A relative folder now belongs to the data folder.
"""

from __future__ import annotations

import os
from pathlib import Path

from drishti.clock import SessionClock
from drishti.config import load_config
from drishti.telemetry import Telemetry


def test_the_default_run_log_is_inside_the_data_folder(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DRISHTI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("DRISHTI_RUNS_DIR", raising=False)
    cfg = load_config()
    resolved = Path(cfg.runs_dir)
    assert resolved.is_absolute(), f"the default run log is still relative: {cfg.runs_dir}"
    assert resolved == tmp_path / "data" / "runs", cfg.runs_dir


def test_an_absolute_run_log_is_left_alone(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DRISHTI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("DRISHTI_RUNS_DIR", str(tmp_path / "elsewhere" / "logs"))
    cfg = load_config()
    assert Path(cfg.runs_dir) == tmp_path / "elsewhere" / "logs"


def test_a_session_log_lands_in_the_data_folder_and_nothing_beside_the_working_directory(
    tmp_path: Path, monkeypatch
) -> None:
    """The failure this prevents: a log written into the directory the client was started from."""
    monkeypatch.setenv("DRISHTI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("DRISHTI_RUNS_DIR", raising=False)
    started_in = tmp_path / "started-here"
    started_in.mkdir()
    monkeypatch.chdir(started_in)
    cfg = load_config()
    log = Telemetry(cfg.runs_dir, SessionClock(), session_id="test-session", enabled=True)
    try:
        log.event("session.start")
    finally:
        log.close()
    assert (tmp_path / "data" / "runs" / "test-session.jsonl").is_file()
    assert not (started_in / "runs").exists(), "a run log was written beside the working directory"
    assert os.listdir(started_in) == [], os.listdir(started_in)
