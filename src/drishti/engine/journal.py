"""One line per action, in a file that says when it was edited.

The question a person asks after the fact is not "did it work" - the pill said that
at the time - it is "what did it do to my machine". A run log answers it in prose and
a trace answers it in memory; neither survives the process, and neither can be shown
to someone else without asking them to trust us.

So every action that goes out is written down as one line: when, what line, what the
screen said before it and after it, whether it reached the client, whether anything
verified it, and why it failed when it did. The file is append-only JSONL, one record
per line, and each record carries the hash of the record before it and its own hash.
An inconsistent chain fails `verify()` at the first link that does not follow.
Verification checks the file that is present; it is not a signed proof of what
was present before. Check a quiescent file or a copy, not a live write.

What this does not do is judge. It is not a gate: it records what happened, including
what failed and what was never verified, and the ending of a run is still decided by
the loop. The hashes make the record tamper-evident, not secret - a journal is a file
on the person's own machine, and the point is that they can hand it to someone else
and that someone can check it. Undo is built on this file rather than beside it
(`engine/undo.py`): a reversal is read from the lines here and written back here as its
own line, so the log holds both what was done and what was taken back.

Nothing here posts input or reads a frame: the caller hands over the
fields, which is what makes it testable without a desktop.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

from drishti.redact import redact
from drishti.private_dir import ensure_private

fcntl: Any
msvcrt: Any
try:
    import fcntl
except ImportError:  # Windows uses the CRT byte-range lock.
    fcntl = None
try:
    import msvcrt
except ImportError:  # POSIX uses flock.
    msvcrt = None

LOCK_WAIT_S = 2.0
_BUSY = {errno.EACCES, errno.EAGAIN, errno.EDEADLK, errno.EINTR}
_TAIL_CHUNK = 8192


@contextmanager
def _append_lock(path: Path) -> Iterator[None]:
    """Use a persistent sidecar, not a sentinel whose existence means locked.

    File descriptors release their OS locks when the process exits, including
    after a crash. The sidecar itself must stay put so waiters use the same file.
    """
    if fcntl is None and msvcrt is None:
        raise OSError(errno.ENOSYS, "this platform cannot lock the action journal")
    fd = os.open(path.with_name(path.name + ".lock"), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        deadline = time.monotonic() + LOCK_WAIT_S
        while True:
            try:
                if fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                else:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                break
            except OSError as exc:
                if exc.errno not in _BUSY:
                    raise
                if time.monotonic() >= deadline:
                    raise TimeoutError("the action journal stayed locked; no record was appended") from exc
                time.sleep(0.01)
        try:
            yield
        finally:
            if fcntl is None:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    finally:
        os.close(fd)  # also releases the POSIX flock


# The first record's `prev` value. A chain has to start somewhere, and a value that
# cannot be mistaken for a hash of anything is the honest start.
GENESIS = "0" * 64


def _canonical(body: dict[str, Any]) -> str:
    """The bytes a hash is taken over: sorted keys, no whitespace, no NaN."""
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(body: dict[str, Any], prev: str) -> str:
    """This record's hash: its own content, and the hash of the one before it."""
    return hashlib.sha256((prev + _canonical(body)).encode("utf-8")).hexdigest()


def _redacted(fields: dict[str, Any]) -> dict[str, Any]:
    """The same mapping with every string in it redacted at the writer.

    The action's evidence is text a person typed, so it leaves through the same door
    as the line does. Numbers and booleans are left alone: a count of characters and a
    yes-or-no are what undo needs, and neither can hold a secret.
    """
    out: dict[str, Any] = {}
    for key, value in fields.items():
        out[str(key)] = redact(value) if isinstance(value, str) else value
    return out


@dataclass(frozen=True)
class Record:
    """One action, as it is written down.

    `before` and `after` are what the screen said, in the loop's own words: the frame
    sequence, the window count, and how much of the screen the client said changed. A
    person reading the file later can tell a click that opened a window from one that
    landed on nothing, without a screenshot being kept.

    `action` is what undo needs and the screen cannot say: which verb ran, how many
    characters it typed, and what the field held on either side of them when the client
    read it back. It is optional, because a journal written before this existed is still
    a journal, and a record without it is a record undo will not guess about.

    `by` is how the line aimed, when it aimed at the screen at all: `name` for a control
    number, `pixel` for a coordinate. It is written by the loop from the decision itself
    (`engine.naming`), so the count of named against pixel lines is read out of this
    file instead of parsed out of the line text afterwards. A record from before this
    field existed has no `by`, which is why `naming.tally` counts those apart.
    """

    at: float
    line: str
    before: str = ""
    after: str = ""
    sent: bool = False
    verified: bool = False
    detail: str = ""
    action: dict[str, Any] | None = None
    planned: bool = False
    by: str = ""

    def body(self) -> dict[str, Any]:
        out = {
            "at": round(float(self.at), 3),
            "line": redact(self.line),
            "before": redact(self.before),
            "after": redact(self.after),
            "sent": bool(self.sent),
            "verified": bool(self.verified),
            "detail": redact(self.detail),
        }
        # Written only when it is true, so a journal from before this field existed still
        # reads as what it was: every line in it was sent, because nothing else was ever
        # written down.
        if self.planned:
            out["planned"] = True
        if self.by:
            out["by"] = self.by
        if self.action:
            out["action"] = _redacted(self.action)
        return out


@dataclass
class Journal:
    """An append-only file of records, each chained to the one before it."""

    path: Path
    clock: Callable[[], float] = time.time
    def __post_init__(self) -> None:
        # Normal paths and symlink spellings of the same journal share a lock.
        self.path = Path(self.path).resolve()

    def _lines(self) -> list[str]:
        if not self.path.exists():
            return []
        return [line for line in self.path.read_text(encoding="utf-8").split("\n") if line.strip()]

    def _last_hash(self) -> str:
        """Read the current tail under the append lock, without scanning the file."""
        try:
            with self.path.open("rb") as stream:
                end = stream.seek(0, os.SEEK_END)
                if end == 0:
                    return GENESIS
                cursor = end - 1
                stream.seek(cursor)
                if stream.read(1) != b"\n":
                    raise ValueError("incomplete last line")
                parts = []
                while cursor:
                    length = min(cursor, _TAIL_CHUNK)
                    cursor -= length
                    stream.seek(cursor)
                    part = stream.read(length)
                    _, separator, tail = part.rpartition(b"\n")
                    parts.append(tail if separator else part)
                    if separator:
                        break
            body = json.loads(b"".join(reversed(parts)))
            if not isinstance(body, dict):
                raise ValueError("the last line is not a record")
            stored = body.pop("hash", None)
            prev = body.get("prev")
            if not isinstance(stored, str) or not isinstance(prev, str) or digest(body, prev) != stored:
                raise ValueError("the last record's hash does not match")
            return stored
        except FileNotFoundError:
            return GENESIS
        except (TypeError, ValueError) as exc:
            raise OSError(errno.EINVAL, "the action journal's last record is invalid; no record was appended") from exc

    def record(
        self,
        line: str,
        *,
        before: str = "",
        after: str = "",
        sent: bool = False,
        verified: bool = False,
        detail: str = "",
        action: dict[str, Any] | None = None,
        planned: bool = False,
        by: str = "",
    ) -> dict[str, Any]:
        """Append one action and return the record as it was written.

        `prev` and `hash` are the chain; everything else is what happened. A line is
        written even when it failed, because a journal that only holds successes
        answers the wrong question. A line that was only planned is written with
        `planned: true` and `sent: false`: a dry run that left no record at all would be
        a run the person cannot read afterwards, and a line recorded as sent would be a
        script presented as the real thing.
        """
        entry = Record(self.clock(), line, before, after, sent, verified, detail, action, planned, by).body()
        ensure_private(self.path.parent)
        with _append_lock(self.path):
            prev = self._last_hash()
            entry["prev"] = prev
            entry["hash"] = digest(entry, prev)
            fd = os.open(self.path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as handle:
                handle.write(_canonical(entry) + "\n")
        return entry

    def record_from(self, fields: dict[str, Any]) -> None:
        """One call for a caller that carries the fields as a mapping.

        The loop hands over what it knows as a dict so the hook stays one type; the
        named arguments are where the shape is actually checked.
        """
        action = fields.get("action")
        self.record(
            str(fields.get("line") or ""),
            before=str(fields.get("before") or ""),
            after=str(fields.get("after") or ""),
            sent=bool(fields.get("sent")),
            verified=bool(fields.get("verified")),
            detail=str(fields.get("detail") or ""),
            action=dict(action) if isinstance(action, dict) else None,
            planned=bool(fields.get("planned")),
            by=str(fields.get("by") or ""),
        )

    def verify(self) -> int | None:
        """The 1-based line number of the first record that does not follow, or None.

        Two ways a file stops following: a record whose own hash does not match its
        content, and a record whose `prev` is not the hash of the line above it. A
        removed line breaks the second; an edited line breaks the first.
        """
        prev = GENESIS
        for number, raw in enumerate(self._lines(), start=1):
            try:
                entry = json.loads(raw)
            except ValueError:
                return number
            if not isinstance(entry, dict):
                return number
            stored = entry.pop("hash", None)
            if not isinstance(stored, str) or entry.get("prev") != prev:
                return number
            if digest(entry, prev) != stored:
                return number
            prev = stored
        return None


def records(path: Path) -> Iterable[dict[str, Any]]:
    """Every record in a journal, oldest first, for a reader that wants to show them."""
    if not Path(path).exists():
        return []
    out = []
    for raw in Path(path).read_text(encoding="utf-8").split("\n"):
        if raw.strip():
            try:
                out.append(json.loads(raw))
            except ValueError:
                continue
    return out
