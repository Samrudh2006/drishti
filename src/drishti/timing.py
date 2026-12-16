"""Where the milliseconds go, measured rather than claimed.

The loop records one entry per phase per step. `table()` prints a readable
summary; the same numbers feed the CLI's `--timing` output and the tests that
guard the observation-reuse path.
"""

from __future__ import annotations

import os
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Iterator


# The variable this used to read carries another project's name, so it is now
# DRISHTI_TIMING. The old name is still read as a fallback for anyone whose
# shell or CI job sets it, and it goes once nothing sets it any more.
LEGACY_TIMING_ENV = "LOCALDIVE_TIMING"


def timing_enabled_default() -> bool:
    raw = os.environ.get("DRISHTI_TIMING") or os.environ.get(LEGACY_TIMING_ENV, "")
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Timings:
    enabled: bool = field(default_factory=timing_enabled_default)
    phases: dict[str, list[float]] = field(default_factory=dict)
    steps: list[dict[str, float]] = field(default_factory=list)

    def add(self, name: str, ms: float) -> None:
        if not self.enabled:
            return
        self.phases.setdefault(name, []).append(float(ms))
        if self.steps and name in self.steps[-1]:
            self.steps[-1][name] += float(ms)
        else:
            if not self.steps:
                self.steps.append({})
            self.steps[-1][name] = self.steps[-1].get(name, 0.0) + float(ms)

    def new_step(self) -> None:
        if self.enabled:
            self.steps.append({})

    def total_ms(self) -> float:
        return sum(sum(values) for values in self.phases.values())

    def summary(self) -> dict[str, dict[str, float]]:
        out: dict[str, dict[str, float]] = {}
        for name, values in self.phases.items():
            ordered = sorted(values)
            count = len(ordered)
            out[name] = {
                "count": float(count),
                "mean_ms": round(sum(ordered) / count, 1),
                "p50_ms": round(ordered[count // 2], 1),
                "max_ms": round(ordered[-1], 1),
                "total_ms": round(sum(ordered), 1),
            }
        return out

    def table(self) -> str:
        summary = self.summary()
        if not summary:
            return "no timings recorded"
        rows = [("phase", "n", "mean", "p50", "max", "total")]
        for name in sorted(summary, key=lambda key: -summary[key]["total_ms"]):
            item = summary[name]
            rows.append(
                (
                    name,
                    str(int(item["count"])),
                    f"{item['mean_ms']:.1f}",
                    f"{item['p50_ms']:.1f}",
                    f"{item['max_ms']:.1f}",
                    f"{item['total_ms']:.0f}",
                )
            )
        widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
        lines = []
        for index, row in enumerate(rows):
            lines.append("  ".join(cell.rjust(widths[i]) for i, cell in enumerate(row)))
            if index == 0:
                lines.append("  ".join("-" * width for width in widths))
        lines.append("")
        lines.append(f"total {self.total_ms():.0f} ms over {len(self.steps)} steps")
        return "\n".join(lines)


@contextmanager
def phase(timings: Timings | None, name: str) -> Iterator[None]:
    if timings is None or not timings.enabled:
        yield
        return
    started = time.perf_counter()
    try:
        yield
    finally:
        timings.add(name, (time.perf_counter() - started) * 1000.0)
