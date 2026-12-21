"""The probe names an exception the process is asked to handle, before anything handles it.

`faulthandler` says nothing about a code whose top bit is clear, or about 0xE06D7363 and
0xE0434352, so a run that dies with no line at all cannot be told apart from a run that was
killed. A vectored handler sees the exception first, logs it, and continues the search, so
what happens next is exactly what would have happened without it.

The first test runs everywhere: it pins the line's shape. The rest need Windows, because a
vectored exception handler is a Windows mechanism.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tests import comtypes_probe

ROOT = Path(__file__).resolve().parents[1]

WINDOWS_ONLY = pytest.mark.skipif(sys.platform != "win32", reason="a vectored exception handler is a Windows mechanism")

# A real access violation, with the handler installed: it must be named before the process
# dies of it. The function is named so the failure, when the log is empty, says which of the
# two happened - no line, or no fault.
CRASH = """
import ctypes
import sys

sys.path.insert(0, __ROOT__)
from tests import comtypes_probe

installed = comtypes_probe.watch_exceptions()
print(f"handler installed: {installed}", flush=True)
if not installed:
    raise SystemExit("the handler was not installed")


def the_frame_that_must_be_named() -> None:
    ctypes.string_at(0)


the_frame_that_must_be_named()
print("the child survived the fault, so the fault never happened")
"""

# An exception that something else handles. The swallower is installed FIRST, so the probe's
# handler - added later, and vectored handlers run newest first - sees it before the swallow
# and logs it. Returning -1 is EXCEPTION_CONTINUE_EXECUTION: the raise returns and the
# process carries on, which is what proves the probe changed nothing.
HANDLED = """
import ctypes
import sys

sys.path.insert(0, __ROOT__)

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
signature = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)


def swallow(pointers):
    return -1


swallower = signature(swallow)
kernel32.AddVectoredExceptionHandler.argtypes = [ctypes.c_ulong, signature]
kernel32.AddVectoredExceptionHandler.restype = ctypes.c_void_p
if not kernel32.AddVectoredExceptionHandler(1, swallower):
    raise SystemExit("the swallowing handler was not installed")

from tests import comtypes_probe

installed = comtypes_probe.watch_exceptions()
print(f"handler installed: {installed}", flush=True)
if not installed:
    raise SystemExit("the handler was not installed")

raise_exception = kernel32.RaiseException
raise_exception.argtypes = [ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p]
raise_exception.restype = None
raise_exception(0xE0001234, 0, 0, None)
print("the run finished normally after a handled exception")
"""

# Ordinary Python exceptions are not SEH exceptions, so a probe that watches SEH must stay
# silent through a run full of them.
PYTHON_EXCEPTIONS = """
import sys

sys.path.insert(0, __ROOT__)
from tests import comtypes_probe

installed = comtypes_probe.watch_exceptions()
print(f"handler installed: {installed}", flush=True)
if not installed:
    raise SystemExit("the handler was not installed")

for _ in range(2000):
    try:
        raise ValueError("caught")
    except ValueError:
        pass
print("the run finished normally")
"""


def _run_child(script: str, tmp_path: Path) -> tuple[int, str]:
    """Run the script with its stderr in a file, and hand back the exit code and that file."""
    log = tmp_path / "child.log"
    # Both streams into the one file. The probe writes its line to stderr, and the scripts
    # print what happened to stdout - so reading only stderr meant the three tests that
    # expect "the run finished normally" could never see it (run 50881934424, shard 3).
    with log.open("wb") as sink:
        done = subprocess.run(
            [sys.executable, "-c", script], cwd=str(ROOT),
            stdout=sink, stderr=subprocess.STDOUT, timeout=120,
        )
    return done.returncode, log.read_text(encoding="utf-8", errors="replace")


def test_the_line_names_the_code_and_the_address() -> None:
    """One line, in hex, with the count that makes the last one before death unambiguous."""
    line = comtypes_probe._seh_line(7, 0xC0000005, 0x7FF9ABCD1234, [0, 0x18]).decode("ascii")
    assert line.endswith("\n") and line.count("\n") == 1
    assert "n=7" in line
    assert "code=0xC0000005" in line
    assert "address=0x00007FF9ABCD1234" in line
    assert "params=2 [0x0 0x18]" in line


def test_a_code_faulthandler_would_ignore_still_gets_a_line() -> None:
    """0xE0434352 is one faulthandler says nothing about; the probe's line is the record."""
    line = comtypes_probe._seh_line(1, 0xE0434352, 0, []).decode("ascii")
    assert "code=0xE0434352" in line
    assert "params=0 []" in line


@WINDOWS_ONLY
def test_a_real_access_violation_is_named_before_the_process_dies(tmp_path: Path) -> None:
    code, text = _run_child(CRASH.replace("__ROOT__", repr(str(ROOT))), tmp_path)
    assert "the child survived the fault" not in text
    assert code != 0, "the child did not die of the fault"
    assert "code=0xC0000005" in text, text
    assert "address=0x" in text, text


@WINDOWS_ONLY
def test_a_handled_exception_is_named_and_the_run_finishes(tmp_path: Path) -> None:
    code, text = _run_child(HANDLED.replace("__ROOT__", repr(str(ROOT))), tmp_path)
    assert "the run finished normally after a handled exception" in text, text
    assert code == 0
    assert "code=0xE0001234" in text, text


@WINDOWS_ONLY
def test_python_exceptions_write_no_line(tmp_path: Path) -> None:
    code, text = _run_child(PYTHON_EXCEPTIONS.replace("__ROOT__", repr(str(ROOT))), tmp_path)
    assert "the run finished normally" in text, text
    assert code == 0
    assert "seh-probe:" not in text, text


class _FakeRecord:
    """The fields of EXCEPTION_RECORD the handler reads, with the real one's shape."""

    def __init__(self, code: int, address: int = 0, parameters: tuple[int, ...] = ()) -> None:
        self.ExceptionCode = code
        self.ExceptionAddress = address
        self.NumberParameters = len(parameters)
        self.ExceptionInformation = list(parameters) + [0] * (15 - len(parameters))


class _FakePointers:
    def __init__(self, record: _FakeRecord) -> None:
        record_pointer = type("RecordPointer", (), {"contents": record})()
        self.contents = type("Pointers", (), {"ExceptionRecord": record_pointer})()


@pytest.fixture()
def a_line_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Point the handler at a file and start the counter from zero for each test."""
    monkeypatch.setattr(comtypes_probe, "_seh_lines", 0)
    monkeypatch.setattr(comtypes_probe, "_seh_inside", False)
    sink = (tmp_path / "lines").open("wb+")
    monkeypatch.setattr(comtypes_probe, "_seh_log_fd", lambda: sink.fileno())
    try:
        yield sink
    finally:
        sink.close()


def _written(sink: Any) -> str:
    sink.seek(0)
    return sink.read().decode("ascii")


def test_the_handler_names_an_exception_and_hands_it_on(a_line_file: Any) -> None:
    answer = comtypes_probe._seh_handler(_FakePointers(_FakeRecord(0xC0000005, 0x7FF9ABCD1234, (0, 0x18))))
    assert answer == 0, "a vectored handler must continue the search, never consume"
    line = _written(a_line_file)
    assert line.count("\n") == 1
    assert "n=1" in line and "code=0xC0000005" in line and "params=2 [0x0 0x18]" in line


def test_thread_naming_is_skipped_and_does_not_use_up_the_counter(a_line_file: Any) -> None:
    assert comtypes_probe._seh_handler(_FakePointers(_FakeRecord(0x406D1388))) == 0
    assert _written(a_line_file) == ""
    assert comtypes_probe._seh_lines == 0


def test_the_handler_stops_writing_but_keeps_handing_on_after_the_cap(
    a_line_file: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(comtypes_probe, "_seh_lines", comtypes_probe._SEH_LIMIT)
    assert comtypes_probe._seh_handler(_FakePointers(_FakeRecord(0xE06D7363))) == 0
    assert _written(a_line_file) == ""
    assert comtypes_probe._seh_lines == comtypes_probe._SEH_LIMIT


def test_a_reentrant_call_writes_nothing(a_line_file: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The handler allocates a line, and an allocation can raise the same exception again."""
    monkeypatch.setattr(comtypes_probe, "_seh_inside", True)
    assert comtypes_probe._seh_handler(_FakePointers(_FakeRecord(0xC0000005))) == 0
    assert _written(a_line_file) == ""
    assert comtypes_probe._seh_lines == 0


def test_the_handler_is_off_unless_the_run_asks_for_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """Default off: an armed Python callback in a fatal path can hang the gate on the build."""
    monkeypatch.delenv(comtypes_probe._SEH_ENV, raising=False)
    assert comtypes_probe.seh_wanted() is False
    monkeypatch.setenv(comtypes_probe._SEH_ENV, "0")
    assert comtypes_probe.seh_wanted() is False
    monkeypatch.setenv(comtypes_probe._SEH_ENV, "1")
    assert comtypes_probe.seh_wanted() is True
