"""One spoken turn, from the moment the person stops talking to the first line the
client carries out.

The numbers this file keeps are the ones a person actually waits through. The
capture-to-plan figure in `docs/MEASURED.md` starts at a capture and stops when a
plan arrives, with a scripted provider, so it carries no model and no speech. This
one starts when the recogniser says the utterance is over and stops when the client
begins to carry out the first line - the first command the brain sends, not the plan
being ready and not a thought on the pill.

Seven marks, six segments, one total:

  heard_end    the utterance is over. From the client: the push-to-talk release or
               the voice gate's `end`, stamped where it happened and carried on
               `input.audio.end`. The brain's receipt of the last audio block is not
               this moment, and using it would hide the upload.
  recognised   the transcript is in hand, after the recogniser ran and the noise
               tags were cleaned. `recognition` is heard_end -> recognised: the
               audio still on the wire plus speech to text.
  routed       the brain knows which lane the request takes and the run is allowed
               to start: the safety gate on the request, the intent match, the
               instant lane, the split, the task. `gate` is recognised -> routed and
               carries no model.
  asked        the model has been asked: the frame is fresh, the element table is
               read. `context` is routed -> asked and is the wait for evidence, not
               for inference.
  planned      the first command line exists. `planning` is asked -> planned: the
               model's own latency, streaming to the first line rather than to the
               end of the reply.
  sent         that line is on the wire. `dispatch` is planned -> sent: the per-line
               safety gate, the rate limit, the label.
  executed     the client began to carry the line out, stamped by the client and
               returned on the result as `started`. `transport` is sent -> executed.

`total` is heard_end -> executed, which is the number to quote. The segments add up
to it; anything left over is reported as `other` rather than dropped, so a bar that
is missing shows as a gap and never as a zero.

What is not in it, and why:

* the person's own speaking time, which they chose;
* a confirmation the turn stopped for - the answer is the person's think time, not
  the product's latency, so those turns are recorded and refused rather than
  averaged in;
* the input itself (a click landing, keys arriving): that is measured separately in
  `docs/MEASURED.md`, and this clock stops where the client starts.

Cost: nothing measurable when off. Every call site checks one attribute that is
None unless `DRISHTI_TIMING` is set, and the record is one JSON line.

Clocks: every mark is `time.time()`, because a spoken turn is stamped at both ends of
one socket - the client's release and the client's first line - and the shipped build
runs the brain on the same machine as the client, where that is one clock. A brain on
another machine would need a clock bridge, and would have to say so; a mark that runs
backwards is refused rather than published, which is what a clock that is not shared
looks like from here.
"""

from __future__ import annotations

import json
import math
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

# The marks, in the order a person waits through them.
MARKS = ("heard_end", "recognised", "routed", "asked", "planned", "sent", "executed")

# Which two marks each segment is the gap between.
SPANS: dict[str, tuple[str, str]] = {
    "recognition": ("heard_end", "recognised"),
    "gate": ("recognised", "routed"),
    "context": ("routed", "asked"),
    "planning": ("asked", "planned"),
    "dispatch": ("planned", "sent"),
    "transport": ("sent", "executed"),
}

SEGMENTS = tuple(SPANS)

# The two segments that only exist when a model was asked. The instant lane answers
# from code, so these are not zero - they are absent, and the table prints a dash.
PLANNED_ONLY = ("context", "planning")

LOG_ENV = "DRISHTI_SPOKEN_LOG"


def enabled() -> bool:
    """Whether a spoken turn is timed at all: the product's one timing switch."""
    from drishti.timing import timing_enabled_default

    return timing_enabled_default()


@dataclass
class Turn:
    """One spoken request: the moments it reached, and the lane it took."""

    lane: str = ""
    style: str = ""
    recogniser: str = ""
    model: str = ""
    outcome: str = "ok"
    notes: list[str] = field(default_factory=list)
    marks: dict[str, float] = field(default_factory=dict)
    confirmed: bool = False

    # ---------------------------------------------------------------- writing
    def mark(self, name: str, at: float | None = None) -> None:
        """Record one moment. The first write wins: a turn has one of each."""
        if name in self.marks:
            return
        self.marks[name] = float(time.time() if at is None else at)

    def has(self, name: str) -> bool:
        return name in self.marks

    # --------------------------------------------------------------- reading
    def segment(self, name: str) -> float | None:
        start, end = SPANS[name]
        a, b = self.marks.get(start), self.marks.get(end)
        if a is None or b is None:
            return None
        return round((b - a) * 1000.0, 1)

    def segments(self) -> dict[str, float | None]:
        return {name: self.segment(name) for name in SEGMENTS}

    def total(self) -> float | None:
        a, b = self.marks.get("heard_end"), self.marks.get("executed")
        if a is None or b is None:
            return None
        return round((b - a) * 1000.0, 1)

    def other(self) -> float | None:
        """The part of the total that no named segment accounts for."""
        total = self.total()
        if total is None:
            return None
        named = [value for value in self.segments().values() if value is not None]
        return round(total - sum(named), 1)

    def problem(self) -> str:
        """Why this turn cannot be published, or "" when it can."""
        if self.outcome != "ok":
            return f"the turn did not reach an action ({self.outcome})"
        if self.confirmed:
            return "the turn stopped for a confirmation: that wait is the person's, not the product's"
        for name in ("heard_end", "executed"):
            if name not in self.marks:
                return f"no {name} mark"
        total = self.total()
        if total is None or not math.isfinite(total):
            return "the total is not a number"
        if total < 0:
            return f"the total runs backwards ({total} ms): the two ends are not on one clock"
        for name, value in self.segments().items():
            if value is not None and value < 0:
                return f"{name} runs backwards ({value} ms)"
        return ""

    def record(self) -> dict[str, Any]:
        """The JSON line: the marks, the segments, the total, and what was measured."""
        return {
            "kind": "spoken_turn",
            "lane": self.lane,
            "style": self.style,
            "recogniser": self.recogniser,
            "model": self.model,
            "outcome": self.outcome,
            "confirmed": self.confirmed,
            "notes": list(self.notes),
            "marks": {name: self.marks[name] for name in MARKS if name in self.marks},
            "segments_ms": self.segments(),
            "other_ms": self.other(),
            "total_ms": self.total(),
            "problem": self.problem(),
        }


class Log:
    """Where the turns go: the session's own log, and a JSONL file when asked."""

    def __init__(self, path: str | Path | None = None, *, write: Any = None) -> None:
        self.path = Path(path) if path else None
        self.write = write  # the session's telemetry event, when it has one

    @classmethod
    def from_env(cls, write: Any = None) -> "Log":
        path = os.environ.get(LOG_ENV) or None
        return cls(path, write=write)

    def add(self, turn: Turn) -> dict[str, Any]:
        record = turn.record()
        if self.write is not None:
            try:
                self.write("spoken_turn", **{k: v for k, v in record.items() if k != "kind"})
            except Exception:  # a log that cannot take it must not end a run
                pass
        if self.path is not None:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            except OSError:
                pass
        return record


def percentiles(values: Iterable[float]) -> dict[str, float]:
    """n, p50 and p95, nearest rank, over the samples given."""
    ordered = sorted(float(v) for v in values)
    n = len(ordered)
    if not n:
        raise ValueError("no samples")

    def rank(q: float) -> float:
        return round(ordered[max(0, min(n - 1, math.ceil(q * n) - 1))], 1)

    return {"n": float(n), "p50": rank(0.50), "p95": rank(0.95), "min": round(ordered[0], 1),
            "max": round(ordered[-1], 1)}


def summary(turns: Iterable[Turn], lane: str | None = None) -> dict[str, dict[str, float]]:
    """Per-segment and total percentiles over a set of turns.

    A set with one turn that cannot be published is refused as a set: a mean taken
    over the turns that happened to be publishable is a number nobody can check.
    `problems()` names every turn that has to go, and a caller that means to drop
    them says so by dropping them first, in the open.
    """
    kept = [t for t in turns if lane is None or t.lane == lane]
    problems = [f"{index}: {t.problem()}" for index, t in enumerate(kept) if t.problem()]
    if problems:
        raise Unpublishable(problems)
    if not kept:
        raise ValueError("no turns to summarise")
    out: dict[str, dict[str, float]] = {}
    for name in (*SEGMENTS, "other", "total"):
        values: list[float] = []
        for turn in kept:
            value = turn.total() if name == "total" else turn.other() if name == "other" else turn.segment(name)
            if value is not None:
                values.append(value)
        if values:
            out[name] = percentiles(values)
    return out


class Unpublishable(ValueError):
    """The turns behind these numbers cannot support a claim, and here is why."""

    def __init__(self, reasons: Iterable[str]) -> None:
        self.reasons = list(reasons)
        super().__init__("; ".join(self.reasons))


def problems(turns: Iterable[Turn]) -> list[str]:
    """Every reason a turn cannot be published, in order, for a report that counts them."""
    return [f"{index}: {turn.problem()}" for index, turn in enumerate(turns) if turn.problem()]


def table(rows: Mapping[str, Mapping[str, float]]) -> str:
    """The published table: one line per segment, a dash where nothing was measured."""
    head = f"{'segment':<12}{'n':>4}{'p50':>10}{'p95':>10}{'min':>10}{'max':>10}   ms"
    lines = [head, "-" * len(head)]
    for name in (*SEGMENTS, "other", "total"):
        row = rows.get(name)
        if row is None:
            lines.append(f"{name:<12}{'-':>4}{'-':>10}{'-':>10}{'-':>10}{'-':>10}")
            continue
        lines.append(
            f"{name:<12}{int(row['n']):>4}{row['p50']:>10.1f}{row['p95']:>10.1f}"
            f"{row['min']:>10.1f}{row['max']:>10.1f}"
        )
    return "\n".join(lines)


def load(path: str | Path) -> list[Turn]:
    """Turns from a JSONL file this module wrote."""
    turns: list[Turn] = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        raw = json.loads(line)
        turns.append(
            Turn(
                lane=str(raw.get("lane", "")),
                style=str(raw.get("style", "")),
                recogniser=str(raw.get("recogniser", "")),
                model=str(raw.get("model", "")),
                outcome=str(raw.get("outcome", "ok")),
                confirmed=bool(raw.get("confirmed", False)),
                notes=[str(n) for n in raw.get("notes", []) or []],
                marks={k: float(v) for k, v in (raw.get("marks") or {}).items()},
            )
        )
    return turns
