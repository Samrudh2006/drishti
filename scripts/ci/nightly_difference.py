"""The two nightly runs, compared test by test, printed where a person reads it.

The nightly exists to measure flakiness rather than assume it: the same sha run twice, and
the difference in outcomes printed into the step summary. This is the difference.

What it reports:

* Every test that did something different in the second run, as one row with both outcomes.
* Every test that ran in one run and not the other, because a test that vanished between two
  runs of the same sha is the same finding as one that flipped.

What it refuses to leave ambiguous. A report of no differences and a script that measured
nothing must not read the same way, so:

* When the two runs agree completely it says so in a sentence, with the number of tests it
  compared. That sentence is the measurement.
* A missing file, an unparseable file, or a file with no test cases in it is an error with
  the path in it, not an empty table. A run that produced no tests did not have a quiet
  night; it did not run.

Exit 0 when the comparison was made, whether or not anything differed: this reports and
does not gate, because a nightly that fails at 3am wakes nobody and the finding is already
in the summary. Exit 1 when it could not compare, so the step goes red instead of printing
a summary that looks like silence.
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Iterable

# A step summary is read by a person, so a run that flipped a thousand tests should not push
# the rest of the summary off the page. When the list is cut it says how many were cut and
# where the whole of it is kept - a short list that looks complete is the same lie as a
# missing one.
TABLE_LIMIT = 100
ARTIFACT = "nightly-junit"

FAILED = "failed"
SKIPPED = "skipped"
PASSED = "passed"


class ComparisonError(Exception):
    """The two runs could not be compared. The message names what to look at."""


def _outcome(case: ET.Element) -> str:
    """What one test case did, from the children the JUnit XML puts on it."""
    tags = {child.tag for child in case}
    if tags & {"failure", "error"}:
        return FAILED
    if SKIPPED in tags:
        return SKIPPED
    return PASSED


def _test_id(case: ET.Element) -> str:
    classname = case.get("classname") or "?"
    name = case.get("name") or "?"
    return f"{classname}::{name}"


def load(path: Path) -> dict[str, str]:
    """Every test case in one run, by id, with what it did.

    The id is `classname::name`, which is the one thing both runs agree on for the same
    test: line numbers and durations differ, and a run's own totals say nothing about which
    tests they are.
    """
    if not path.is_file():
        raise ComparisonError(f"{path} is not there: the run that writes it did not run, or wrote somewhere else")
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise ComparisonError(
            f"{path} is not XML this can read ({exc}); a truncated junit file means the run died mid-write"
        ) from exc
    cases = [case for case in root.iter("testcase")]
    if not cases:
        raise ComparisonError(
            f"{path} holds no test cases: a run with no tests in it is a run that did not happen, "
            "not a run that found nothing wrong"
        )
    return {_test_id(case): _outcome(case) for case in cases}


def _counts(run: dict[str, str]) -> str:
    counts = Counter(run.values())
    parts = [f"{len(run)} tests"]
    for name in (PASSED, FAILED, SKIPPED):
        if counts[name]:
            parts.append(f"{counts[name]} {name}")
    return " - ".join([parts[0], ", ".join(parts[1:])]) if len(parts) > 1 else parts[0]


def _tests(count: int) -> str:
    """`1 test` or `2 tests`, because a summary that says "1 tests" reads like a template."""
    return f"{count} test" if count == 1 else f"{count} tests"


def _rows(changed: Iterable[tuple[str, str, str]]) -> list[str]:
    rows = ["| test | run 1 | run 2 |", "| --- | --- | --- |"]
    for test, first, second in changed:
        rows.append(f"| `{test}` | {first} | {second} |")
    return rows


def render(first_path: Path, first: dict[str, str], second_path: Path, second: dict[str, str]) -> str:
    """The step summary: what each run was, and every test where they disagree."""
    lines = [
        "## the suite twice on one sha",
        "",
        f"Run 1 (`{first_path}`): {_counts(first)}",
        f"Run 2 (`{second_path}`): {_counts(second)}",
        "",
    ]
    both = sorted(set(first) & set(second))
    flipped = [(test, first[test], second[test]) for test in both if first[test] != second[test]]
    only_first = sorted(set(first) - set(second))
    only_second = sorted(set(second) - set(first))

    if flipped:
        lines.append(f"### {_tests(len(flipped))} did something different in the second run")
        lines.append("")
        shown = flipped[:TABLE_LIMIT]
        lines.extend(_rows(shown))
        if len(flipped) > len(shown):
            lines.append("")
            lines.append(
                f"And {len(flipped) - len(shown)} more: the table stops at {TABLE_LIMIT}. "
                f"Both files are kept as the `{ARTIFACT}` artifact."
            )
        lines.append("")
    else:
        lines.append("### Nothing changed")
        lines.append("")
        if len(both) == 1:
            lines.append(
                "The one test that ran in both runs did the same thing in both. That is a measured "
                "zero: both files were read in full and compared test by test, not a report with "
                "nothing in it."
            )
        else:
            lines.append(
                f"All {len(both)} tests ran in both runs and each did the same thing both times. "
                "That is a measured zero: both files were read in full and compared test by test, "
                "not a report with nothing in it."
            )
        lines.append("")

    if only_first:
        lines.append(f"### {_tests(len(only_first))} ran in the first run and not the second")
        lines.append("")
        lines.extend(_rows((test, first[test], "did not run") for test in only_first[:TABLE_LIMIT]))
        if len(only_first) > TABLE_LIMIT:
            lines.append("")
            lines.append(f"And {len(only_first) - TABLE_LIMIT} more, cut at {TABLE_LIMIT}.")
        lines.append("")

    if only_second:
        lines.append(f"### {_tests(len(only_second))} ran in the second run and not the first")
        lines.append("")
        lines.extend(_rows((test, "did not run", second[test]) for test in only_second[:TABLE_LIMIT]))
        if len(only_second) > TABLE_LIMIT:
            lines.append("")
            lines.append(f"And {len(only_second) - TABLE_LIMIT} more, cut at {TABLE_LIMIT}.")
        lines.append("")

    return "\n".join(lines)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: nightly_difference.py RUN1.xml RUN2.xml", file=sys.stderr)
        return 1
    first_path, second_path = Path(argv[0]), Path(argv[1])
    try:
        first = load(first_path)
        second = load(second_path)
    except ComparisonError as exc:
        print(f"nightly_difference: {exc}", file=sys.stderr)
        return 1
    print(render(first_path, first, second_path, second))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
