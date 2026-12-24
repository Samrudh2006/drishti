"""The numbers `docs/SCORECARD.md` states, so a measurement can hold its row to them.

A row that carries a number, and a check that only asserts a floor, is how F2 came to say
"7 of 7 and 6 of 6" for two page-generations while the walk was finding 12 and 7: the
number in the row was never compared with anything, so growing a page cost nothing. Each
measurement now reads its own row and asserts the exact count it found, which means a page
that grows fails the check that measures it and the row has to move with it.
"""

from __future__ import annotations

import re
from pathlib import Path

SCORECARD = Path(__file__).resolve().parents[1] / "docs" / "SCORECARD.md"


def row(letter: str) -> str:
    for line in SCORECARD.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"| {letter} |"):
            return line
    raise AssertionError(f"docs/SCORECARD.md has no {letter} row")


def counts(letter: str, pattern: str) -> list[int]:
    found = re.search(pattern, row(letter))
    assert found, (
        f"the {letter} row no longer states its counts in the shape this check reads, so the "
        f"measurement cannot be held to it: {row(letter)[:240]}"
    )
    return [int(group) for group in found.groups()]
