"""The threads a test started, not every thread in the process.

A check like "no worker outlived this" has to mean this test. Comparing against every
thread in the process turns another file's leak into a failure here, and the next person
spends the hour on the wrong file: that is what happened when `tests/test_audio_bridge.py`
left a transcription worker running and three tests in
`tests/test_audio_bridge_lifecycle.py` failed for it, each naming a thread it never
started.
"""

from __future__ import annotations

import threading

WORKER = "drishti-audio"


def live(name: str = WORKER) -> set[threading.Thread]:
    """The threads with this name that are running now, so a test can name its own."""
    return {thread for thread in threading.enumerate() if thread.name == name}


def outlived(before: set[threading.Thread], name: str = WORKER) -> list[threading.Thread]:
    """The threads with this name that were not running when `before` was taken."""
    return sorted(live(name) - before, key=lambda thread: thread.ident or 0)
