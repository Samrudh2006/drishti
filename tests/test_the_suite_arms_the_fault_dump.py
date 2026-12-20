"""The suite's fault dump is armed, and it survives the capture that would swallow it.

pytest arms `faulthandler` for every run, and on run 6ed728e2 that is what printed every
thread's stack for `Windows fatal exception: code 0x80000003`. So "nothing was armed" is not
what went wrong there, and a test that only asks `faulthandler.is_enabled()` would pass on a
tree that had not changed at all.

What pytest's arming does not prove is that the dump reaches the runner. It dups stderr at
`pytest_configure`, by which time capture may already own fd 2, and a dump written into a
capture file is lost when the process dies without flushing. The child below reproduces that
exactly: it arms, then points fd 2 at the null device the way fd-level capture does, then
dies of a real fault. The dump still naming the function it died in is the arming carrying it.
"""

from __future__ import annotations

import faulthandler
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tests import fault_dump

ROOT = Path(__file__).resolve().parents[1]

# The frame that has to appear in the dump. A named function, not a lambda: the dump prints
# the function's name, and an unnamed frame would make the assertion unreadable.
CHILD = """
import os
import signal
import sys

sys.path.insert(0, {root!r})
from tests import fault_dump

armed = fault_dump.arm()
if armed is None:
    raise SystemExit("nothing was armed")

# What fd-level capture does to a process: point fd 2 somewhere else. Only the descriptor
# the arming took for itself still reaches the file this process was started with.
null = os.open(os.devnull, os.O_WRONLY)
os.dup2(null, 2)


def the_frame_that_must_be_named() -> None:
    {fault}


the_frame_that_must_be_named()
print("the child survived the fault, so the fault never happened")
"""


def _a_real_fault() -> str:
    """One expression that kills this process the way the Windows lane dies."""
    if sys.platform == "win32":
        # An access violation, the same family faulthandler names on Windows.
        return '__import__("ctypes").string_at(0)'
    return "signal.raise_signal(signal.SIGSEGV)"


def test_arming_returns_a_descriptor_and_is_idempotent() -> None:
    first = fault_dump.arm()
    assert first is not None, "faulthandler could not be armed on this interpreter"
    assert fault_dump.arm() == first, "a second arming took another descriptor"
    assert faulthandler.is_enabled()


def test_a_healthy_run_arms_no_timer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(fault_dump.HANG_SECONDS_ENV, raising=False)
    calls: list[Any] = []
    monkeypatch.setattr(faulthandler, "dump_traceback_later", lambda *a, **k: calls.append((a, k)))
    assert fault_dump.arm_hang_dump(3) is None
    assert calls == []


def test_the_timer_waits_the_named_seconds_and_fires_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(fault_dump.HANG_SECONDS_ENV, "900")
    calls: list[Any] = []
    monkeypatch.setattr(faulthandler, "dump_traceback_later", lambda *a, **k: calls.append((a, k)))
    assert fault_dump.arm_hang_dump(3) == 900.0
    assert calls == [((900.0,), {"repeat": False, "file": 3})]


@pytest.mark.parametrize("raw", ["soon", "0", "-5", ""])
def test_a_value_that_is_not_a_positive_number_arms_nothing(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv(fault_dump.HANG_SECONDS_ENV, raw)
    calls: list[Any] = []
    monkeypatch.setattr(faulthandler, "dump_traceback_later", lambda *a, **k: calls.append((a, k)))
    assert fault_dump.arm_hang_dump(3) is None
    assert calls == []


def test_a_fatal_fault_names_the_frame_it_died_in(tmp_path: Path) -> None:
    """The dump reaches the file this process started with, not the descriptor capture took.

    Mutation: arm with `file=source` instead of `file=os.dup(source)` and this fails - the
    dump goes to the null device, the log comes back empty, and the child's frame is named
    nowhere. That is the whole point of taking a descriptor of its own.
    """
    script = CHILD.format(root=str(ROOT), fault=_a_real_fault())
    log = tmp_path / "child.log"
    with log.open("wb") as sink:
        done = subprocess.run(
            [sys.executable, "-c", script], cwd=str(ROOT), stdout=subprocess.PIPE, stderr=sink, timeout=120
        )
    text = log.read_text("utf-8", "replace")
    assert b"the child survived" not in (done.stdout or b""), "the child did not fault at all"
    assert done.returncode != 0
    assert "the_frame_that_must_be_named" in text, text
    assert "Fatal Python error" in text or "Windows fatal exception" in text, text
