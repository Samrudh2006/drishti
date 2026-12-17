"""Where the time went, in named clocks, with a guardrail on the numbers.

A speed claim is worth what the run behind it is worth. Six clocks, each a gap
between two moments a run really reached:

  endpoint   the request went out -> the reply started (the model's own latency)
  pointer    the reply started -> the point on the screen is known
  action     the point is known -> the input is posted
  feedback   the input is posted -> the first frame that changed
  answer     the input is posted -> the sentence the person hears
  done       the request went out -> the run ended

And the guardrail: a number cannot be published from a run that did not happen or
lost its clock. A planned run did nothing, a duplicate run id counts one run twice,
a failed endpoint is not a measurement of that endpoint, a missing mark is not a
zero, and a clock that is not a finite non-negative number is not a clock. Every
one of those is refused here rather than discovered in a comparison later.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

# The order the scorecard prints them in: the order a person waits through them.
CLOCKS = ("endpoint", "pointer", "action", "feedback", "answer", "done")

# Which two moments each clock is the gap between.
SPANS: dict[str, tuple[str, str]] = {
    "endpoint": ("asked", "started"),
    "pointer": ("started", "pointed"),
    "action": ("pointed", "posted"),
    "feedback": ("posted", "changed"),
    "answer": ("posted", "heard"),
    "done": ("asked", "ended"),
}


class Unpublishable(ValueError):
    """The runs behind these numbers cannot support a claim."""

    def __init__(self, reasons: Iterable[str]) -> None:
        self.reasons = list(reasons)
        super().__init__("; ".join(self.reasons))


@dataclass
class Run:
    """One measured run: its id, what it was, and the moments it reached."""

    run_id: str
    scenario: str = ""
    marks: dict[str, float] = field(default_factory=dict)
    outcome: str = "ok"
    planned: bool = False

    def clock(self, name: str) -> float | None:
        start, end = SPANS[name]
        a, b = self.marks.get(start), self.marks.get(end)
        if a is None or b is None:
            return None
        return round((float(b) - float(a)) * 1000.0, 1)

    def clocks(self) -> dict[str, float | None]:
        return {name: self.clock(name) for name in CLOCKS}

    def reason(self) -> str:
        """Why this run cannot be published, or ""."""
        if self.planned:
            return f"{self.run_id}: planned, so nothing happened to measure"
        if self.outcome != "ok":
            return f"{self.run_id}: the endpoint did not answer ({self.outcome})"
        for name, value in self.clocks().items():
            if value is None:
                return f"{self.run_id}: the {name} clock has no marks"
            if not math.isfinite(value):
                return f"{self.run_id}: the {name} clock is not a number"
            if value < 0:
                return f"{self.run_id}: the {name} clock runs backwards ({value} ms)"
        return ""


def check(runs: Iterable[Run]) -> list[str]:
    """Everything wrong with these runs as evidence, in the order found."""
    runs = list(runs)
    reasons: list[str] = []
    if not runs:
        return ["no run was measured"]
    seen: set[str] = set()
    for run in runs:
        if run.run_id in seen:
            reasons.append(f"{run.run_id}: the same run id appears twice")
        seen.add(run.run_id)
        why = run.reason()
        if why:
            reasons.append(why)
    return reasons


def summary(runs: Iterable[Run]) -> dict[str, dict[str, float]]:
    """Mean and p50 per clock, over runs that pass the guardrail."""
    runs = list(runs)
    reasons = check(runs)
    if reasons:
        raise Unpublishable(reasons)
    out: dict[str, dict[str, float]] = {}
    for name in CLOCKS:
        values = sorted(float(run.clock(name) or 0.0) for run in runs)
        out[name] = {
            "count": float(len(values)),
            "mean_ms": round(sum(values) / len(values), 1),
            "p50_ms": round(values[len(values) // 2], 1),
        }
    return out


def compare(runs: Iterable[Run], baseline: Iterable[Run]) -> dict[str, dict[str, float]]:
    """Each clock before and after, and the difference, for the same scenario."""
    now = summary(runs)
    before = summary(baseline)
    scenarios = {run.scenario for run in list(runs) + list(baseline)}
    if len(scenarios) > 1:
        raise Unpublishable([f"two different scenarios cannot be compared: {', '.join(sorted(scenarios))}"])
    out: dict[str, dict[str, float]] = {}
    for name in CLOCKS:
        out[name] = {
            "before_ms": before[name]["mean_ms"],
            "after_ms": now[name]["mean_ms"],
            "delta_ms": round(now[name]["mean_ms"] - before[name]["mean_ms"], 1),
        }
    return out


def table(rows: Mapping[str, Mapping[str, float]]) -> str:
    """The scorecard: one line per clock, a dash where a number does not apply."""
    if not rows:
        return "no clocks measured"
    head = f"{'clock':<10}{'before':>9}{'after':>9}{'delta':>9}"
    lines = [head, "-" * len(head)]
    for name in CLOCKS:
        row = rows.get(name)
        if row is None:
            continue
        before = row.get("before_ms")
        after = row.get("after_ms")
        delta = row.get("delta_ms", row.get("mean_ms"))
        cells = []
        for value in (before, after, delta):
            cells.append(f"{'-':>9}" if value is None else f"{value:>9.0f}")
        lines.append(f"{name:<10}" + "".join(cells))
    return "\n".join(lines)


def load(path: str | Path) -> list[Run]:
    """Runs from a JSON file: a list of {run_id, scenario, marks, outcome, planned}."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        raw = raw.get("runs", [])
    return [
        Run(
            run_id=str(item.get("run_id", "")),
            scenario=str(item.get("scenario", "")),
            marks={key: float(value) for key, value in (item.get("marks") or {}).items()},
            outcome=str(item.get("outcome", "ok")),
            planned=bool(item.get("planned", False)),
        )
        for item in raw
    ]


def save(runs: Iterable[Run], path: str | Path) -> None:
    payload = {"runs": [{"run_id": run.run_id, "scenario": run.scenario, "marks": run.marks,
                         "outcome": run.outcome, "planned": run.planned} for run in runs]}
    Path(path).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def rows(runs: Iterable[Run], baseline: Iterable[Run] | None = None) -> dict[str, dict[str, float]]:
    """The scorecard's own numbers: after only, or before and after."""
    if baseline is not None:
        return compare(runs, baseline)
    return {name: {"mean_ms": value["mean_ms"]} for name, value in summary(runs).items()}


def as_dict(runs: Iterable[Run]) -> dict[str, Any]:
    """The whole measurement, for a run record."""
    return {"clocks": summary(runs), "runs": [run.run_id for run in runs]}
