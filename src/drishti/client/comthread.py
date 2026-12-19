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


class _Watch:
    """A finder that records who imports `comtypes` and then gets out of the way."""

    def find_spec(self, fullname: str, path: object = None, target: ModuleType | None = None) -> None:
        if fullname == "comtypes" and "thread" not in FIRST:
            FIRST["thread"] = threading.current_thread().name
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
    """One line at exit: which thread imported `comtypes`, or that it was already here."""
    if "thread" in FIRST:
        print(f"comtypes-first-importer: {FIRST['thread']}", flush=True)
    elif "already_imported" in FIRST:
        print(f"comtypes-first-importer: {FIRST['already_imported']}", flush=True)
    else:
        print("comtypes-first-importer: never imported", flush=True)
