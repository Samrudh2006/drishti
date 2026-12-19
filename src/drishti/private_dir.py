"""The data folder is private, whoever opens it.

Every store under ~/.drishti - notes, journal, tasks, automations, lessons, the handoff
state - creates its folder with mode 0700, and `mkdir(mode=...)` only applies at
creation. A folder made under a looser umask before this rule existed stays readable, and
nothing noticed: the only place that checked was the control socket's own path.

The rule is the one the socket path already used, applied in one place and called by every
store: if the folder belongs to us and others can read it but not write it, nothing can
have been planted there, so tightening it is safe and is what we do; if it belongs to
somebody else, or others can write to it, we refuse with a sentence that names the path
rather than running with a readable notes store.

Refusing rather than quietly chmod-ing something we were not asked to touch is the
deliberate half: a folder others can write to may already hold something that was put
there, and changing its mode would hide that rather than report it.
"""

from __future__ import annotations

import os
from pathlib import Path

__all__ = ["PRIVATE", "ensure_private"]

# What a data folder must be: owner only.
PRIVATE = 0o700


def ensure_private(directory: Path) -> None:
    """Make `directory` owner-only, or refuse with the path in the sentence.

    Raises PermissionError when the folder is not ours or others can write to it, because
    then it is not a folder this program may quietly take over.
    """
    directory.mkdir(mode=PRIVATE, parents=True, exist_ok=True)
    if os.name == "nt":  # pragma: no cover - Windows has no POSIX mode to check
        return
    info = directory.stat()
    others = info.st_mode & 0o077
    if not others:
        return
    if info.st_uid == os.getuid() and not info.st_mode & 0o022:
        # Made earlier under the default umask: others could read it but never write to
        # it, so nothing can have been planted and tightening is safe.
        directory.chmod(PRIVATE)
        return
    raise PermissionError(f"{directory} must be private (0700), and it is not: change its mode, or move the data")
