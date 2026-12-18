"""A bare launch is proven by what a person sees, not by a process existing.

The installer's step used to start the exe, sleep six seconds, print whether it had
exited, and pass either way. That is how every person who installed v0.1.2 met an error
box first: a bare launch was background mode with no app named, `Client.open` refused
that pair in one sentence, and a windowed build put the sentence in a modal box and
exited 1.

`scripts/ci/installed_start_check.py` is the check that replaced it, and it runs only on
Windows because the screen grab and the window enumeration are Windows. The decisions it
makes are not: which process it starts and with what arguments, when the launch counts as
gone, when a message box fails the step, and when the page has to answer. Those are here,
with the process, the screen and the windows faked, so a version of this check that would
go green over an error box goes red in the suite instead of on a runner.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "scripts" / "ci" / "installed_start_check.py"

spec = importlib.util.spec_from_file_location("installed_start_check_under_test", PATH)
assert spec is not None and spec.loader is not None
check = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = check
spec.loader.exec_module(check)


class Process:
    """A client process: alive until a test says otherwise."""

    def __init__(self, exit_code: int | None = None) -> None:
        self.pid = 4242
        self.exit_code = exit_code

    def poll(self) -> int | None:
        return self.exit_code


class Calls:
    def __init__(self, process: Process) -> None:
        self.process = process
        self.started: list[list[str]] = []
        self.killed: list[list[str]] = []

    def Popen(self, argv: list[str], *args: Any, **kwargs: Any) -> Process:  # noqa: N802 - the name subprocess uses
        self.started.append(argv)
        return self.process

    def run(self, argv: list[str], *args: Any, **kwargs: Any) -> Any:
        self.killed.append(argv)
        return SimpleNamespace(returncode=0, stdout="", stderr="")


@pytest.fixture()
def exe(tmp_path: Path) -> Path:
    path = tmp_path / "drishti-client.exe"
    path.write_bytes(b"MZ")
    return path


def fake(
    monkeypatch: pytest.MonkeyPatch,
    *,
    exit_code: int | None = None,
    alive_by_name: bool = False,
    pids: set[int] | None = None,
    boxes: list[str] | None = None,
    page: tuple[str, int, str] = ("http://127.0.0.1:9/s/token/", 200, "hold Ctrl Alt Space"),
) -> Calls:
    process = Process(exit_code)
    calls = Calls(process)
    monkeypatch.setattr(check, "subprocess", SimpleNamespace(Popen=calls.Popen, run=calls.run))
    monkeypatch.setattr(check, "time", SimpleNamespace(sleep=lambda _s: None, monotonic=lambda: 0.0))
    monkeypatch.setattr(check, "grab", lambda path: None)
    monkeypatch.setattr(check, "client_running", lambda: alive_by_name)
    monkeypatch.setattr(check, "client_pids", lambda: pids if pids is not None else set())
    monkeypatch.setattr(check, "error_boxes", lambda ours: list(boxes or []))
    monkeypatch.setattr(check, "first_run_page", lambda out, exe=None: page)
    return calls


def test_the_launch_has_no_arguments_at_all(tmp_path: Path, exe: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = fake(monkeypatch)
    assert check.check_exe(exe, tmp_path, 1.0) == 0
    assert calls.started == [[str(exe)]], "the launch carried arguments, so it is not what a double-click does"


def test_a_launch_that_is_gone_fails_the_check(tmp_path: Path, exe: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake(monkeypatch, exit_code=1)
    assert check.check_exe(exe, tmp_path, 1.0) == 1


def test_a_launch_that_exited_fails_even_when_a_client_is_running_by_name(
    tmp_path: Path, exe: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A client left running from an earlier step must not make this launch look alive."""
    fake(monkeypatch, exit_code=1, alive_by_name=True)
    assert check.check_exe(exe, tmp_path, 1.0) == 1, "a launch that exited passed because some other client was running"


def test_a_launch_that_is_still_running_by_its_handle_passes(
    tmp_path: Path, exe: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake(monkeypatch, exit_code=None)
    assert check.check_exe(exe, tmp_path, 1.0) == 0


def test_an_error_box_fails_the_check(tmp_path: Path, exe: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake(monkeypatch, alive_by_name=True, boxes=["Drishti: Refused: Background mode acts on one app"])
    assert check.check_exe(exe, tmp_path, 1.0) == 1, "an error box on screen passed the check"


def test_a_page_that_does_not_answer_fails_the_check(tmp_path: Path, exe: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake(monkeypatch, alive_by_name=True, page=("http://127.0.0.1:9/s/token/", 0, "connection refused"))
    assert check.check_exe(exe, tmp_path, 1.0) == 1


def test_a_page_without_the_page_in_it_fails_the_check(tmp_path: Path, exe: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake(monkeypatch, alive_by_name=True, page=("http://127.0.0.1:9/s/token/", 200, "<html>nothing</html>"))
    assert check.check_exe(exe, tmp_path, 1.0) == 1


def test_a_launch_that_stays_up_and_serves_the_page_passes(
    tmp_path: Path, exe: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake(monkeypatch, alive_by_name=True)
    assert check.check_exe(exe, tmp_path, 1.0) == 0


def test_what_the_check_started_is_stopped(tmp_path: Path, exe: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A leftover client holds files open in the install folder, and the next step blames it."""
    calls = fake(monkeypatch, alive_by_name=True, pids={4242, 4243})
    check.check_exe(exe, tmp_path, 1.0)
    killed = [argv for argv in calls.killed if "taskkill" in argv[0]]
    assert [argv[2] for argv in killed] == ["4242", "4243"]
    assert all("/T" in argv for argv in killed), "a plain kill leaves the brain it started running"


def test_a_client_that_is_not_there_is_a_failure_not_a_crash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake(monkeypatch)
    assert check.check_exe(tmp_path / "missing.exe", tmp_path, 1.0) == 1
