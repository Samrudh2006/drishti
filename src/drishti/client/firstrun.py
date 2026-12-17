"""One line on the first run, and never again.

A first run has to be honest about what it is: it plans and does not act, because the
default mode is a dry run. The line says so in the product's own word for that state,
`planned`, and names the two things that would let it act - a model key or a local
model, and drive mode with consent.

It is said once. A line that appears on every launch is a line people learn to click
past. The marker lives in the user's own state folder, and `DRISHTI_STATE_DIR` moves
it so a test never writes into a real profile.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

PLANNED = (
    "planned: this run plans and does not act. Add a model key, or start a local model, "
    "and run in drive mode with consent to let it act."
)


def state_dir() -> Path:
    override = os.environ.get("DRISHTI_STATE_DIR")
    if override:
        return Path(override)
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_STATE_HOME") or str(Path.home())
    return Path(base) / "Drishti"


def marker() -> Path:
    return state_dir() / "first-run"


def say_planned_once(say: Callable[[str], None] = print) -> bool:
    """Say the line once and record that it was said. True when it was said now.

    A folder that cannot be written is not a reason to hide the line: it is said, and
    said again next time, which is worse than once and better than never.
    """
    path = marker()
    if path.exists():
        return False
    said = False
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("seen\n", encoding="utf-8")
        said = True
    except OSError:
        said = True
    say(PLANNED)
    return said
