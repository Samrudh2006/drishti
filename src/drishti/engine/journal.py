"""One line per action, in a file that says when it was edited.

The question a person asks after the fact is not "did it work" - the pill said that
at the time - it is "what did it do to my machine". A run log answers it in prose and
a trace answers it in memory; neither survives the process, and neither can be shown
to someone else without asking them to trust us.

So every action that goes out is written down as one line: when, what line, what the
screen said before it and after it, whether it reached the client, whether anything
verified it, and why it failed when it did. The file is append-only JSONL, one record
per line, and each record carries the hash of the record before it and its own hash.
An edited line, a deleted line or a reordered file therefore cannot pass `verify()`:
the chain breaks at the first record that does not follow from the one above it, and
the break is reported with its line number rather than as "the journal is bad".

What this does not do is judge. It is not a gate and it is not an undo: it records
what happened, including what failed and what was never verified, and the ending of a
run is still decided by the loop. The hashes make the record tamper-evident, not
secret - a journal is a file on the person's own machine, and the point is that they
can hand it to someone else and that someone can check it.

Nothing here writes to the screen, waits, or reads a frame: the caller hands over the
fields, which is what makes it testable without a desktop.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from drishti.redact import redact

# The first record's `prev` value. A chain has to start somewhere, and a value that
# cannot be mistaken for a hash of anything is the honest start.
GENESIS = "0" * 64


def _canonical(body: dict[str, Any]) -> str:
    """The bytes a hash is taken over: sorted keys, no whitespace, no NaN."""
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(body: dict[str, Any], prev: str) -> str:
    """This record's hash: its own content, and the hash of the one before it."""
    return hashlib.sha256((prev + _canonical(body)).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Record:
    """One action, as it is written down.

    `before` and `after` are what the screen said, in the loop's own words: the frame
    sequence, the window count, and how much of the screen the client said changed. A
    person reading the file later can tell a click that opened a window from one that
    landed on nothing, without a screenshot being kept.
    """

    at: float
    line: str
    before: str = ""
    after: str = ""
    sent: bool = False
    verified: bool = False
    detail: str = ""

    def body(self) -> dict[str, Any]:
        return {
            "at": round(float(self.at), 3),
            "line": redact(self.line),
            "before": redact(self.before),
            "after": redact(self.after),
            "sent": bool(self.sent),
            "verified": bool(self.verified),
            "detail": redact(self.detail),
        }


@dataclass
class Journal:
    """An append-only file of records, each chained to the one before it."""

    path: Path
    clock: Callable[[], float] = time.time
    # The hash of the last record written or read, so a second open continues the
    # chain instead of starting a new one in the same file.
    prev: str = field(default=GENESIS)

    def __post_init__(self) -> None:
        self.path = Path(self.path)
        last = self._last_hash()
        if last is not None:
            self.prev = last

    def _lines(self) -> list[str]:
        if not self.path.exists():
            return []
        return [line for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _last_hash(self) -> str | None:
        lines = self._lines()
        if not lines:
            return None
        try:
            return str(json.loads(lines[-1])["hash"])
        except (ValueError, KeyError, TypeError):
            return None

    def record(
        self,
        line: str,
        *,
        before: str = "",
        after: str = "",
        sent: bool = False,
        verified: bool = False,
        detail: str = "",
    ) -> dict[str, Any]:
        """Append one action and return the record as it was written.

        `prev` and `hash` are the chain; everything else is what happened. A line is
        written even when it failed, because a journal that only holds successes
        answers the wrong question.
        """
        entry = Record(self.clock(), line, before, after, sent, verified, detail).body()
        entry["prev"] = self.prev
        entry["hash"] = digest(entry, self.prev)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as handle:
            handle.write(_canonical(entry) + "\n")
        self.prev = entry["hash"]
        return entry

    def record_from(self, fields: dict[str, Any]) -> None:
        """One call for a caller that carries the fields as a mapping.

        The loop hands over what it knows as a dict so the hook stays one type; the
        named arguments are where the shape is actually checked.
        """
        self.record(
            str(fields.get("line") or ""),
            before=str(fields.get("before") or ""),
            after=str(fields.get("after") or ""),
            sent=bool(fields.get("sent")),
            verified=bool(fields.get("verified")),
            detail=str(fields.get("detail") or ""),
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
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        if raw.strip():
            try:
                out.append(json.loads(raw))
            except ValueError:
                continue
    return out
