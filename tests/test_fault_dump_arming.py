"""The fault dump arms when it can and stays quiet when it cannot.

On 19 December the Windows job carried DRISHTI_FAULT_DUMP=1 for the whole pytest step,
and thirty-six tests that only call the CLI's main() failed with
io.UnsupportedOperation: fileno before running a command: faulthandler needs a real file
descriptor and pytest's captured stderr has none. A diagnostic hook that fails the run it
is there to diagnose is worse than no hook, so both directions are pinned here.
"""

from __future__ import annotations

import io
import sys

import pytest

from drishti import cli


class _Captured(io.StringIO):
    """A stream shaped like pytest's capture object: no file descriptor."""

    def fileno(self) -> int:
        raise io.UnsupportedOperation("fileno")


def test_a_stream_with_no_descriptor_does_not_stop_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRISHTI_FAULT_DUMP", "1")
    monkeypatch.setattr(sys, "stderr", _Captured())
    monkeypatch.setattr(sys, "__stderr__", _Captured())
    cli._arm_fault_dump()


def test_a_real_stream_arms_the_dump(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRISHTI_FAULT_DUMP", "1")
    monkeypatch.setenv("DRISHTI_FAULT_DUMP_SECONDS", "7")
    armed: list[tuple[float, bool, int | None]] = []

    import faulthandler

    def record(timeout: float, repeat: bool = False, file: object = None, exit: bool = False) -> None:
        armed.append((timeout, repeat, file if isinstance(file, int) else None))

    monkeypatch.setattr(faulthandler, "dump_traceback_later", record)
    cli._arm_fault_dump()
    assert armed == [(7.0, True, sys.stderr.fileno())]


def test_without_the_variable_nothing_is_armed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DRISHTI_FAULT_DUMP", raising=False)
    armed: list[object] = []

    import faulthandler

    monkeypatch.setattr(faulthandler, "dump_traceback_later", lambda *a, **k: armed.append(a))
    cli._arm_fault_dump()
    assert armed == []


def test_main_runs_to_completion_when_stderr_has_no_descriptor(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The condition the runner has and this box does not: a captured stderr, and the
    variable set. main() must reach its own exit code rather than raising."""
    monkeypatch.setenv("DRISHTI_FAULT_DUMP", "1")
    monkeypatch.setattr(sys, "stderr", _Captured())
    monkeypatch.setattr(sys, "__stderr__", _Captured())
    # argparse is what answers an empty command line, which means main() got past the
    # arming and reached its own code rather than raising in the hook.
    with pytest.raises(SystemExit) as exit_info:
        cli.main([])
    assert exit_info.value.code == 2
