"""What Drishti may do in one app, and what it may do in the next one.

A single global answer to "how much may Drishti do" is the wrong shape: a person wants
it to work in their editor and to look at their bank without touching it, in the same
session, without changing a setting in between. So the level is per app, and an app's
level is about that app only.

Three levels, and one default:

* **read only** - it may look, point, read and describe, and nothing else. Every line
  that would act in that app is refused before the client sees it.
* **confirm** - it may do ordinary work, and anything that changes something asks first.
  This is the default, for every app nobody has set: the safe answer that still works,
  so a person who has never opened this file is not protected by being unable to use
  the product.
* **free** - ordinary work goes ahead without a question. A spend, a send or a delete
  still asks: see `tiers.before`, where that cell is not up to this file.

Two rules make the per-app promise real rather than decorative:

* **Nothing is global.** There is no wildcard, no "all apps" row and no fallback that
  widens one app's level onto another. A lookup is by the app's own name and nothing
  else, and an app that is not in the file gets the default.
* **A file that cannot be read is not a file that says "free".** A broken or unreadable
  store answers the default for every app, never the loosest level.

The names are matched the way the per-app notes match them (`app_notes.app_key`), so
"Notepad", "notepad.exe" and a full path to notepad.exe are one app, and "Notepad++" is
another.
"""

from __future__ import annotations

import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from drishti.app_notes import app_key

FILE_NAME = "app-permissions.json"

READ_ONLY = "read_only"
CONFIRM = "confirm"
FREE = "free"
LEVELS = (READ_ONLY, CONFIRM, FREE)

# The level of an app nobody has set. The safe one that still works: ordinary work goes
# ahead, anything that changes something asks.
DEFAULT = CONFIRM

_VERSION = 1
MAX_APPS = 200
MAX_APP_NAME = 256


class AppPermissionsError(ValueError):
    """A level or an app name this store refuses."""


def _leaf(app: Any) -> str:
    """The app's name from whatever the client reports: a path, an .exe, or a name."""
    if not isinstance(app, str):
        return ""
    return app.strip().strip("\"'").replace("\\", "/").rsplit("/", 1)[-1]


def key(app: Any) -> str:
    """How app names are compared. Empty when there is no name to compare."""
    return app_key(_leaf(app))


def _check_level(level: Any) -> str:
    if not isinstance(level, str) or level.strip().lower() not in LEVELS:
        raise AppPermissionsError(f"level must be one of {', '.join(LEVELS)}")
    return level.strip().lower()


def _check_app(app: Any) -> str:
    name = _leaf(app)
    if not name or len(name) > MAX_APP_NAME or not name.isprintable():
        raise AppPermissionsError("app name is empty or not printable")
    return name


def _readable(rows: dict[str, Any]) -> dict[str, str]:
    """A stored table cut to what this module can use. A hand-edited file is not a
    reason to fail a task, so anything unusable falls out and the app gets the
    default."""
    out: dict[str, str] = {}
    for name, level in rows.items():
        if len(out) >= MAX_APPS:
            break
        try:
            out[_check_app(name)] = _check_level(level)
        except AppPermissionsError:
            continue
    return out


class AppPermissions:
    """The per-app levels, in one owner-only JSON file in the data folder."""

    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser()

    @classmethod
    def in_data_dir(cls, data_dir: str | Path) -> AppPermissions:
        return cls(Path(data_dir).expanduser() / FILE_NAME)

    # ------------------------------------------------------------------ read
    def _read(self) -> dict[str, str]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            return {}
        rows = raw.get("apps") if isinstance(raw, dict) else None
        if not isinstance(rows, dict):
            return {}
        version = raw.get("version", _VERSION)
        if type(version) is not int or version != _VERSION:
            return {}
        return _readable(rows)

    def rows(self) -> dict[str, str]:
        """Every app that has a level set, by the name it was set under."""
        return self._read()

    def level(self, app: Any) -> str:
        """This app's level. Never raises, and never borrows another app's answer."""
        wanted = key(app)
        if not wanted:
            return DEFAULT
        for name, level in self._read().items():
            if key(name) == wanted:
                return level
        return DEFAULT

    def describe(self, app: Any) -> str:
        """The level and whether it was set or defaulted, for a person reading a report."""
        stored = self.level(app)
        return f"{stored} (set)" if key(app) and key(app) in {key(n) for n in self._read()} else f"{stored} (default)"

    # ----------------------------------------------------------------- write
    @contextmanager
    def _locked(self) -> Any:
        """One writer at a time, with an atomic replace, as the notes store does it."""
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.path.with_name(self.path.name + ".lock"), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            try:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX)
            except ImportError:  # Windows: the atomic replace below still keeps it whole
                pass
            yield
        finally:
            os.close(fd)  # closing releases a flock

    def _write(self, rows: dict[str, str]) -> None:
        if not rows:
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass
            return
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=self.path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:  # mkstemp makes it 0600
                json.dump({"version": _VERSION, "apps": rows}, fh, ensure_ascii=False, indent=2, sort_keys=True)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def set(self, app: Any, level: Any) -> tuple[str, str]:
        """Set one app's level; returns (the name it is stored under, the level)."""
        name, wanted = _check_app(app), _check_level(level)
        with self._locked():
            rows = self._read()
            stored = next((existing for existing in rows if key(existing) == key(name)), name)
            rows[stored] = wanted
            if len(rows) > MAX_APPS:
                raise AppPermissionsError(f"at most {MAX_APPS} apps can be set")
            self._write(rows)
            return stored, wanted

    def clear(self, app: Any) -> str | None:
        """Forget one app's level, so it goes back to the default."""
        wanted = key(app)
        if not wanted:
            return None
        with self._locked():
            rows = self._read()
            stored = next((name for name in rows if key(name) == wanted), None)
            if stored is None:
                return None
            del rows[stored]
            self._write(rows)
            return stored

    def clear_all(self) -> None:
        with self._locked():
            self._write({})
