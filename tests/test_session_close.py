"""Shutting a session down says when the tasks could not be saved.

`close()` registered the store's own close as a cleanup callback, so a save that failed
there raised out of the shutdown path: the person got a traceback at exit instead of a
line telling them their tasks did not reach the disk, and whatever the caller does after
closing did not run.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from drishti.config import Config
from drishti.server.session import Session


class Ws:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, message: str) -> None:
        self.sent.append(json.loads(message))


def session(tmp_path: Path) -> Session:
    cfg = Config()
    cfg.data_dir = str(tmp_path / "data")
    cfg.runs_dir = str(tmp_path / "runs")
    (tmp_path / "data").mkdir()
    (tmp_path / "runs").mkdir()
    return Session(cfg, ws=Ws())


def test_a_save_that_fails_at_close_is_reported_and_does_not_raise(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    s = session(tmp_path)
    s.tasks.add("buy milk")

    def full_disk() -> None:
        raise OSError(28, "No space left on device")

    s.tasks.save = full_disk  # type: ignore[method-assign]

    asyncio.run(s.close())  # must not raise

    err = capsys.readouterr().err
    assert "could not save" in err, f"a failed save at shutdown was silent: {err!r}"
    assert "No space left on device" in err, err


def test_a_normal_close_still_saves_and_says_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The guard: the ordinary shutdown saves, says nothing, and leaves the store usable.

    The store is shared by every session in the process now, so closing one session
    saves it rather than closing it: a closed store would break the next connection.
    What has to be true is that the save happened.
    """
    s = session(tmp_path)
    s.tasks.add("buy milk")
    asyncio.run(s.close())
    assert "could not save" not in capsys.readouterr().err
    again = Session(s.cfg, ws=Ws())
    assert [t.title for t in again.tasks.list()] == ["buy milk"]
