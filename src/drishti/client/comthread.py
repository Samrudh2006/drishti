"""Which thread first imported `comtypes`, printed at exit.

`comtypes` opens a single-threaded apartment on whichever thread imports it and closes it
from an `atexit` handler, which runs on the main thread. If those are different threads the
pair is unbalanced, and on Windows that reaches an assertion in `combase.dll` - the
`0x80000003` breakpoint with no `Fatal Python error` line that four CI runs have died on.

The mechanism is in someone else's source and the thread is a fact about this process, so it
is measured rather than argued: a finder that records the importing thread's name and then
declines the import, and one line at exit saying which thread it was. A job that aborts and a
job that does not can then be compared by name instead of by guess.

Cost when nothing goes wrong: one `find_spec` call per import, and one line at exit.
"""

from __future__ import annotations

import atexit
import sys
import threading
from types import ModuleType

FIRST: dict[str, str] = {}
_REGISTERED: list[bool] = []


CO_E_NOTINITIALIZED = 0x800401F0


def apartment_state() -> str:
    """The COM apartment the calling thread is in: `STA`, `MTA`, `none`, or why it is unknown.

    `CoGetApartmentType` answers only about the thread that asks, and it initializes nothing,
    so this can be asked from a finder, a worker or an exit handler without changing what it
    measures. `none` is `CO_E_NOTINITIALIZED`: the thread has no apartment. That is the fact a
    thread name alone cannot give - a retired thread says nothing about whether its
    `CoUninitialize` ran, but this asked on the thread itself does.
    """
    if sys.platform != "win32":
        return "n/a (not Windows)"
    try:
        import ctypes

        win_dll = getattr(ctypes, "WinDLL", None)
        if win_dll is None:
            return "unknown (no WinDLL)"
        ole32 = win_dll("ole32")
        kind = ctypes.c_ulong()
        qualifier = ctypes.c_ulong()
        result = ole32.CoGetApartmentType(ctypes.byref(kind), ctypes.byref(qualifier))
        code = result & 0xFFFFFFFF
        if code == CO_E_NOTINITIALIZED:
            return "none"
        if code != 0:
            return f"unknown (0x{code:08X})"
        # APTTYPE: 0 STA, 1 MTA, 2 NA, 3 MAINSTA. The line exists to be read by a person,
        # so it says the name; "type 3" was a number where a word belonged, and the
        # Windows runner is where a main single-threaded apartment turns up.
        return {0: "STA", 1: "MTA", 2: "NA", 3: "MAINSTA"}.get(kind.value, f"type {kind.value}")
    except Exception:  # the measurement must never be the thing that fails
        return "unknown"


def os_thread_id() -> int | None:
    """The OS thread id, which is what a native crash dump names. None where it is unknown."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        win_dll = getattr(ctypes, "WinDLL", None)
        if win_dll is None:
            return None
        return int(win_dll("kernel32").GetCurrentThreadId())
    except Exception:
        return None


class _Watch:
    """A finder that records who imports `comtypes` and then gets out of the way."""

    def find_spec(self, fullname: str, path: object = None, target: ModuleType | None = None) -> None:
        if fullname == "comtypes" and "thread" not in FIRST:
            FIRST["thread"] = threading.current_thread().name
            FIRST["apartment_before_import"] = apartment_state()
            ident = os_thread_id()
            if ident is not None:
                FIRST["os_thread"] = str(ident)
        return None


def watch() -> None:
    """Start watching, and say who it was when the process ends.

    Called from the entry point and again from `tests/conftest.py`, because the abort
    happens in the suite and not in `python -m drishti.client` - a watcher installed only at
    the entry point would be silent for exactly the runs that matter. If `comtypes` is
    already in `sys.modules` by then, the apartment was opened before our code ran at all,
    and the line says so rather than reporting a thread we did not observe.
    """
    if "thread" in FIRST:
        return
    if "comtypes" in sys.modules:
        FIRST.setdefault("already_imported", f"already-imported (seen on {threading.current_thread().name})")
    elif not any(isinstance(finder, _Watch) for finder in sys.meta_path):
        sys.meta_path.insert(0, _Watch())
    if not _REGISTERED:
        _REGISTERED.append(True)
        atexit.register(_say)


def _say() -> None:
    """One line at exit: which thread imported `comtypes`, and what the apartment did.

    The thread name is half the answer. The other half is the apartment: if the main thread
    still has one at exit, `comtypes`'s `CoUninitialize` did not run on it, which is the
    unbalanced pair the breakpoint comes from. Asked here, on the exit thread itself.
    """
    at_exit = apartment_state()
    if "thread" in FIRST:
        print(
            f"comtypes-first-importer: {FIRST['thread']} "
            f"(os thread {FIRST.get('os_thread', 'unknown')}, "
            f"apartment before import: {FIRST.get('apartment_before_import', 'unknown')}, "
            f"apartment as the body exits: {FIRST.get('apartment_as_the_body_exits', 'unknown')}, "
            f"apartment at exit on this thread: {at_exit})",
            flush=True,
        )
    elif "already_imported" in FIRST:
        print(f"comtypes-first-importer: {FIRST['already_imported']}, apartment at exit on this thread: {at_exit}", flush=True)
    else:
        print(f"comtypes-first-importer: never imported, apartment at exit on this thread: {at_exit}", flush=True)
