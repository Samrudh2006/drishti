"""A log file the packaged client can write to, because a windowed exe has no console.

The client is built as a windowed executable, so anything it would have printed goes
nowhere: not to the person using it, not to a runner, not to a terminal someone opened.
That is why "the setup window did not open" could not be read on the icon-entry runner
even after the sentence existed, and it is the same reason a person who says "it does not
work" cannot be helped - the app has nowhere to write the reason.

So it writes to `%LOCALAPPDATA%\\Drishti\\drishti.log` (or `$XDG_STATE_HOME`, or
`~/.local/state/drishti` off Windows), appending, and truncating rather than rotating when
it grows past `MAX_BYTES`.

Two rules, both load-bearing:

* **It never raises.** A log that can stop the app is worse than no log, so every failure
  here - an unwritable folder, a full disk, a read-only profile - is swallowed.
* **Nothing leaves the machine.** No telemetry, no network, no identifiers beyond what the
  app is already doing. The file is for the person and for whoever they ask to look.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

MAX_BYTES = 1 << 20  # 1 MiB, then start again from empty rather than growing forever


def path() -> Path:
    """Where the log goes on this machine. Never raises."""
    try:
        if sys.platform == "win32":
            base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
            return Path(base) / "Drishti" / "drishti.log"
        state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
        return Path(state) / "drishti" / "drishti.log"
    except Exception:
        return Path("drishti.log")


def build() -> str:
    """The version, and the commit it was built from when the build says so. Never raises."""
    try:
        from drishti import __version__

        version = f"drishti {__version__}"
    except Exception:
        version = "drishti unknown version"
    try:
        from drishti import _build

        if _build.SHA:
            return f"{version} ({_build.SHA[:12]})"
    except Exception:
        pass
    return f"{version} (source checkout)"


def write(line: str) -> None:
    """Append one line with a timestamp. Swallows every failure, on purpose."""
    try:
        target = path()
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            if target.exists() and target.stat().st_size > MAX_BYTES:
                target.write_text("", encoding="utf-8")
        except OSError:
            pass
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with target.open("a", encoding="utf-8") as handle:
            handle.write(f"{stamp} {line}\n")
    except Exception:
        return
