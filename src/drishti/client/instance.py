"""One client per machine, so two launches cannot make two pills and two sessions.

There was no guard at all: launching twice gave two pills, two hotkeys and two sessions
against one brain, and the second one's dismissal killed a brain the first was using.

The lock is a file in the state folder, held for the life of the process:

* Windows takes an exclusive lock with `msvcrt.locking`, which the operating system
  releases when the process ends however it ends - including a kill.
* Everywhere else takes `flock`, which behaves the same way.

A file rather than a named mutex because it is one implementation on every platform and
it can be tested without a desktop. The cost is that the lock lives beside the log
rather than in the kernel's namespace, and a state folder on a network share would not
do - which is why the path comes from the same place the log does.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any, BinaryIO, Callable

_held: list[BinaryIO] = []
_held_path: Path | None = None
_mutex: int | None = None

# The name Inno Setup checks through `AppMutex`. The installer script carries the same
# string and `tests/test_installer_mutex.py` fails if the two ever disagree, because a
# guard whose two halves name different things is a guard that never fires.
INSTALLER_MUTEX = "Local\\Drishti"


def _state_dir() -> Path:
    from drishti.client import applog

    return applog.path().parent


def lock_path() -> Path:
    return _state_dir() / "client.lock"


def setup_request() -> Path:
    return _state_dir() / "show-setup.request"


def request_setup() -> bool:
    """A second Start launch asks the running client to show its own panel."""
    path = setup_request()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        return True
    except OSError:
        return False


def take_setup_request(*, now: Callable[[], float] = time.time) -> bool:
    path = setup_request()
    try:
        age = now() - path.stat().st_mtime
        path.unlink()
    except OSError:
        return False
    # An app that crashed between the request and the open must not surprise the
    # user's next sign-in with a window left over from yesterday's Start press.
    return 0 <= age <= 60


def watch_setup_requests(show: Callable[[], object]) -> Callable[[], None]:
    stop = threading.Event()

    def watch() -> None:
        while not stop.wait(0.25):
            if take_setup_request():
                try:
                    show()
                except Exception as exc:
                    from drishti.client import applog

                    applog.write(f"setup: Start request failed ({type(exc).__name__})")

    threading.Thread(target=watch, name="drishti-start-menu", daemon=True).start()
    return stop.set


def acquire() -> bool:
    """True when this process is the only client. False when another one holds it.

    A second call for the same lock file in the same process is True. The lock says
    "one client on this machine", not "one call to main", and the first version refused
    the second call: anything that enters the entry point twice in one process - every
    parametrised test that drives `main`, and a launcher that retries - was told Drishti
    was already running when it was the same Drishti.

    Keyed on the path, not on "we hold something": a process that holds one state
    folder's lock has not locked another's, and answering True there would let a second
    client into a folder nobody holds.
    """
    global _held_path
    path = lock_path()
    if _held and _held_path == path:
        return True
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(path, "a+b")  # noqa: SIM115 - held for the life of the process
    except OSError:
        return True  # a state folder we cannot write is not a reason to refuse to start
    try:
        if os.name == "nt":
            import msvcrt

            lock: Any = msvcrt  # typed loosely: these names only exist on Windows
            handle.seek(0)
            lock.locking(handle.fileno(), lock.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return False
    _held.append(handle)
    _held_path = path
    hold_installer_mutex()
    return True


def hold_installer_mutex() -> bool:
    """Create the named mutex an installer checks before it replaces files.

    Why this exists beside the file lock: an upgrade overwrites `drishti-brain.exe` and
    the client that started it, and replacing the file of a program that is running
    leaves the person with a session talking to something whose file changed underneath
    it. The file lock is the product's own guard; this is the same fact in the one form
    an installer can read, since Inno Setup can only ask whether a named mutex is open.

    It is not a lock and it refuses nothing here: a second client is refused by
    `acquire`, and this only says "a Drishti program is running" to anything that looks.
    Windows only, because a named mutex is a Windows object; elsewhere the same question
    is asked by the file lock and answered by the installer's own check on Linux
    packaging, which has no equivalent directive.

    Returns True when the name is now held by this process. A failure to create it
    returns False rather than raising: a machine where this cannot be created must still
    start, and the cost of False is an installer that cannot tell - which is where we
    were before this existed.
    """
    global _mutex
    if _mutex is not None:
        return True
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import WinDLL  # type: ignore[attr-defined]  # only exists on Windows

        kernel32 = WinDLL("kernel32", use_last_error=True)
        create = kernel32.CreateMutexW
        create.restype = ctypes.c_void_p
        create.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        handle = create(None, 0, INSTALLER_MUTEX)
    except Exception:
        return False
    if not handle:
        return False
    _mutex = int(handle)
    return True


def release() -> None:
    """Drop the lock. The process ending does this too; this is for a clean exit."""
    global _held_path
    _held_path = None
    while _held:
        handle = _held.pop()
        try:
            if os.name == "nt":
                import msvcrt

                lock: Any = msvcrt
                handle.seek(0)
                lock.locking(handle.fileno(), lock.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            handle.close()
        except OSError:
            pass
