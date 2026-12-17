"""The licence and the notices, inside the build and readable from it.

MIT requires the copyright and permission notice to travel with every copy that is
distributed. The shipped client exe is such a copy - it bundles the vendored brain
for its protocol types - so the two files go into the bundle and the exe can show
them: `drishti-client --licence` prints them, or shows them in a message box in a
windowed build where there is no console to print to.

A file beside the exe in the release is the other half of the same obligation, and
the release carries both.
"""

from __future__ import annotations

import sys
from pathlib import Path

FILES = ("LICENSE", "NOTICE")


def folder() -> Path:
    """Where the notice files are: beside the code, or inside the bundle."""
    frozen = getattr(sys, "_MEIPASS", None)
    if frozen:
        return Path(frozen) / "drishti"
    # src/drishti/client/notices.py -> the repository root
    return Path(__file__).resolve().parents[3]


def paths() -> list[Path]:
    return [folder() / name for name in FILES]


def text() -> str:
    """The two files as one block, or a sentence naming what is missing."""
    parts: list[str] = []
    for path in paths():
        try:
            parts.append(path.read_text(encoding="utf-8"))
        except OSError:
            parts.append(f"{path.name}: not found in this build at {path}")
    return "\n\n".join(parts).strip() + "\n"


def show() -> int:
    """Print the notices, or show them in a box when there is no console."""
    from . import trouble

    body = text()
    trouble.say(body, title="Drishti licence and notices")
    return 0 if all(path.is_file() for path in paths()) else 1
