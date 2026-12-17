"""The local run log: one JSONL file per session, nothing ever leaves the machine.

Each line is one record with `t` (seconds into the session), `type`, and whatever
fields the caller passed. Frames are never stored, only their sizes and timestamps,
but typed text is, so `runs/` is private: a new directory is 0700 and every file is
0600, and an existing directory keeps whatever mode its owner gave it.

The format is a contract, not an implementation detail: `drishti replay` and the
benchmark read these files, so the shape here does not change. What is written and
what is read are checked against one schema, so a record that would break a reader
is refused when it is written, with the field named, instead of being discovered
later by whoever opens the file.

JSON has no NaN and no infinity. A field that cannot be represented - a NaN, an
infinity, an object nobody described - is an error in the caller, and it is raised
where it happens rather than written as `NaN` or as "<Thing object at 0x...>".
"""

from __future__ import annotations

import json
import os
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Protocol, cast

from drishti.redact import redact_record


class Clock(Protocol):
    """Whatever the log times itself against: seconds, monotonic, from a start."""

    def now(self) -> float: ...


# What a record is. `type` is on every record, because the replay switches on it and
# nothing else. `t` is on every record this module writes, and is checked when it is
# there, but a log written by hand or by an older build may leave it out and the
# replay copes with that, so it is not required here.
SCHEMA: dict[str, tuple[type, ...]] = {"type": (str,)}
OPTIONAL: dict[str, tuple[type, ...]] = {"t": (int, float)}


def _wrong_key(record: dict[str, Any]) -> str | None:
    """The first key that does not match the schema, or None if the record is fine."""
    for key, kinds in SCHEMA.items():
        if not isinstance(record.get(key), kinds):
            return key
    for key, kinds in OPTIONAL.items():
        if key in record and not isinstance(record[key], kinds):
            return key
    return None


class Telemetry:
    """One session's log. `event()` appends a record; `close()` finishes the file."""

    def __init__(
        self,
        runs_dir: str | Path,
        clock: Clock,
        session_id: str | None = None,
        enabled: bool = True,
    ) -> None:
        self.clock = clock
        self.session_id = session_id or time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        self.enabled = enabled
        self.path: Path | None = None
        self._fh: Any = None
        if not enabled:
            return
        directory = Path(runs_dir)
        # Typed text lands here: a new runs dir and every log are owner-only. An
        # existing dir keeps the mode its owner gave it.
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = directory / f"{self.session_id}.jsonl"
        fd = os.open(self.path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
        self._fh = os.fdopen(fd, "a", encoding="utf-8")

    def event(self, type_: str, **fields: Any) -> None:
        """Append one record. Raises if a field cannot be written as JSON."""
        if not self._fh:
            return
        now = self.clock.now()
        # Round only what is a number: a clock that answers with something else has
        # to reach the schema check below, so the error names the field.
        record = cast("dict[str, Any]", redact_record(
            {"t": round(now, 4) if isinstance(now, (int, float)) else now, "type": type_, **fields}
        ))
        wrong = _wrong_key(record)
        if wrong is not None:
            raise TypeError(f"a run record needs {wrong!r} as {(SCHEMA | OPTIONAL)[wrong]}, got {record.get(wrong)!r}")
        try:
            line = json.dumps(record, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise TypeError(f"cannot write a {type_!r} run record: {_blame(record)}") from exc
        self._fh.write(line + "\n")
        self._fh.flush()

    def close(self) -> None:
        if self._fh:
            self._fh.close()
            self._fh = None


def _blame(record: dict[str, Any]) -> str:
    """Name the fields that cannot be written, one at a time, for the error message."""
    bad = []
    for name, value in record.items():
        try:
            json.dumps(value, allow_nan=False)
        except (TypeError, ValueError):
            bad.append(f"{name}={type(value).__name__}")
    return ", ".join(bad) if bad else "a field that cannot be written as JSON"


class RunRecordError(ValueError):
    """A file that is not a run log, at a line the message names."""

    def __init__(self, line: int, message: str, *, unterminated: bool = False) -> None:
        super().__init__(f"line {line}: {message}")
        self.unterminated = unterminated


def iter_run(path: str | Path) -> Iterator[dict[str, Any]]:
    """Read the records in order, saying so when the last write was interrupted."""
    # utf-8-sig drops the BOM Windows PowerShell may put at the start of the file.
    with Path(path).open("r", encoding="utf-8-sig", errors="strict") as fh:
        lineno = 0
        while True:
            lineno += 1
            try:
                line = fh.readline()
            except UnicodeDecodeError as exc:
                # A session that died inside a multi-byte character: the records
                # before it are whole and are still worth reading.
                raise RunRecordError(
                    lineno,
                    "invalid UTF-8",
                    unterminated=exc.reason == "unexpected end of data",
                ) from None
            if not line:
                return
            if not line.strip():
                continue
            unterminated = not line.endswith("\n")
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                raise RunRecordError(lineno, "invalid JSON record", unterminated=unterminated) from None
            if not isinstance(record, dict):
                raise RunRecordError(lineno, "expected an event object", unterminated=unterminated)
            wrong = _wrong_key(record)
            if wrong is not None:
                raise RunRecordError(
                    lineno,
                    f"expected {wrong!r} as {(SCHEMA | OPTIONAL)[wrong]}, got {record.get(wrong)!r}",
                    unterminated=unterminated,
                )
            yield record


def read_run(path: str | Path) -> list[dict[str, Any]]:
    return list(iter_run(path))
