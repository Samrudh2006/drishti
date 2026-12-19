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


class _Watch:
    """A finder that records who imports `comtypes` and then gets out of the way."""

    def find_spec(self, fullname: str, path: object = None, target: ModuleType | None = None) -> None:
        if fullname == "comtypes" and "thread" not in FIRST:
            FIRST["thread"] = threading.current_thread().name
        return None


def watch() -> None:
    """Start watching, and say who it was when the process ends."""
    if "thread" in FIRST:
        return
    if not any(isinstance(finder, _Watch) for finder in sys.meta_path):
        sys.meta_path.insert(0, _Watch())
    atexit.register(lambda: print(f"comtypes-first-importer: {FIRST.get('thread', 'never imported')}", flush=True))
