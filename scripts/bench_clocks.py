"""Print the six clocks for a set of measured runs, and the change from a baseline.

The numbers come from runs that happened: a JSON file of the moments each run
reached (see drishti.speed). Nothing here measures anything itself - it is the
scorecard, and it refuses to print a number the runs cannot support.

    python scripts/bench_clocks.py runs.json
    python scripts/bench_clocks.py after.json --baseline before.json
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

from drishti.speed import Unpublishable, load, rows, table  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", help="JSON file of measured runs")
    parser.add_argument("--baseline", help="JSON file of the runs to compare against")
    args = parser.parse_args(argv)
    after = load(args.runs)
    before = load(args.baseline) if args.baseline else None
    try:
        print(table(rows(after, before)))
    except Unpublishable as exc:
        print("not publishable:")
        for reason in exc.reasons:
            print(f"  {reason}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
