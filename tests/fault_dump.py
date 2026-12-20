"""The suite's fault dump: armed once, at conftest import, and quiet unless something dies.

pytest arms `faulthandler` on its own. `_pytest/faulthandler.py` calls
`enable(file=os.dup(stderr_fileno))` in `pytest_configure`, and on run 6ed728e2 that is what
printed every thread's stack for `Windows fatal exception: code 0x80000003`. So the suite was
not running unarmed, and a second `enable()` that changed nothing would be a commit that
proved nothing.

Two things pytest's arming does not give the Windows lane, and this module does:

- Its dup is taken at `pytest_configure`, after capture may already have pointed fd 2 at a
  temporary file. A dump written through that descriptor is inside a file pytest never gets
  to flush if the process dies. This takes its own dup of the real fd 2 as early as the
  suite can run code, so a hard death still reaches the runner's log.
- A hang is not a crash: nothing is fatal, the process is alive and silent, and no dump is
  printed. `arm_hang_dump()` gives that a timer, off unless `DRISHTI_FAULT_DUMP_SECONDS`
  says how long to wait, so a slow but healthy run never prints one and nobody learns to
  ignore the output.

Neither call changes a passing run: they print nothing unless a fatal signal fires or the
named time passes with the process still running.
"""

from __future__ import annotations

import faulthandler
import io
import os
import sys
from contextlib import suppress

# How long a run may go without finishing before its stacks are printed. Off by default:
# a timer that fires on a slow-but-healthy run is noise.
HANG_SECONDS_ENV = "DRISHTI_FAULT_DUMP_SECONDS"

_ARMED_FD: int | None = None


def _a_real_stderr_fd() -> int | None:
    """The first stream that is backed by a descriptor: capture objects have none."""
    for stream in (sys.__stderr__, sys.stderr):
        if stream is None:
            continue
        try:
            fd = stream.fileno()
        except (AttributeError, OSError, ValueError, io.UnsupportedOperation):
            continue
        if fd is not None and fd >= 0:
            return int(fd)
    return None


def arm() -> int | None:
    """Point faulthandler at its own dup of stderr. The descriptor it armed, or None.

    Its own dup, not fd 2: pytest's capture points fd 2 at a temporary file for the length
    of the session, and a dump written through fd 2 goes there instead of the log. A
    descriptor taken now keeps reaching the file this process was started with.

    Safe to call again, and it has to be: pytest re-arms faulthandler in its own
    `pytest_configure` with a dup of whatever fd 2 is by then, which replaces this one. The
    call in `pytest_sessionstart` puts it back, and nothing has faulted by then.
    """
    global _ARMED_FD
    if _ARMED_FD is not None:
        faulthandler.enable(file=_ARMED_FD, all_threads=True)
        return _ARMED_FD
    if not hasattr(faulthandler, "enable"):
        return None
    source = _a_real_stderr_fd()
    if source is None:
        return None
    try:
        fd = os.dup(source)
    except OSError:
        return None
    try:
        faulthandler.enable(file=fd, all_threads=True)
    except (OSError, ValueError, RuntimeError):
        # A hook that cannot arm must not fail the run it is there to diagnose.
        with suppress(OSError):
            os.close(fd)
        return None
    _ARMED_FD = fd
    return fd


def armed_fd() -> int | None:
    """The descriptor the dump is armed on, so a second writer can use the same one.

    The probe's exception handler writes there rather than to fd 2: under pytest's fd-level
    capture, fd 2 is a temporary file, and a line written into it is lost with the process.
    """
    return _ARMED_FD


def arm_hang_dump(fd: int | None = None) -> float | None:
    """Print every thread's stack once, if the run is still going after the named seconds.

    Off unless DRISHTI_FAULT_DUMP_SECONDS is set to a positive number, so the default run
    is untouched. Returns the seconds armed, or None when nothing was armed.
    """
    raw = os.environ.get(HANG_SECONDS_ENV)
    if not raw:
        return None
    try:
        seconds = float(raw)
    except ValueError:
        return None
    if seconds <= 0:
        return None
    if not hasattr(faulthandler, "dump_traceback_later"):
        return None
    target = fd if fd is not None else arm()
    # Once, not repeating: the question is what the run was doing when it stopped moving,
    # and a repeated dump turns one answer into a wall of identical stacks.
    faulthandler.dump_traceback_later(seconds, repeat=False, file=target)
    return seconds
