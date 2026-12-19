"""One process-wide lock around everything that reads the desktop.

UI Automation and the window enumeration are two different API families that end up in
the same place: user32 and the accessibility provider. Two threads inside them at once is
what crashed the Windows runner - the dump shows a thread in the window walk while
another read the desktop - and it is reachable on a real laptop, because the watch runs
on its own thread (engine/watch.py) and calls list_windows() while a session's reader
walks UI Automation.

The lock is taken by the CALLER, not by the worker that does the read. That is the whole
reason it cannot reintroduce the freeze it exists to prevent: a provider stuck inside a
COM call would hold the lock for ever if the worker took it, and the watch thread would
then block for as long as the provider did. Taken by the caller, the lock is released
when that caller's own deadline expires - the worker is abandoned (already daemon, already
recorded) and the degraded window is what keeps anything else out for the next minute,
so the abandoned thread is alone in there rather than holding a door shut.

Nothing here waits indefinitely. `held` returns whether the desktop was free, and the
caller decides what to say when it was not.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Iterator

__all__ = ["DESKTOP", "held"]

# One lock for the whole process, because the resource it guards is the whole process's:
# the desktop belongs to the machine, not to a reader.
DESKTOP = threading.Lock()


@contextmanager
def held(timeout_s: float) -> Iterator[bool]:
    """Hold the desktop lock for at most `timeout_s`, and say whether it was taken."""
    got = DESKTOP.acquire(timeout=max(0.0, timeout_s)) if timeout_s > 0 else DESKTOP.acquire(blocking=False)
    try:
        yield got
    finally:
        if got:
            DESKTOP.release()
