"""Every glob a build spec names must match something.

PyInstaller treats a glob in `datas` that matches nothing as an error, so a spec that
names a file no checkout has breaks the build rather than shipping without it. That is
what happened to the brain build: `packaging/drishti.spec` asked for
`../skills/*/replay.json`, no skill in the tree carries a recording, and `brain-exe`
failed with "Unable to find ... replay.json" from the commit that added the line.

A glob that is meant to be optional is written as a list comprehension over the matches,
which this test does not see as a glob, so the rule is: a glob string in a spec has to
match at least one file in this checkout.
"""

from __future__ import annotations

import glob
import re
from pathlib import Path

PACKAGING = Path(__file__).resolve().parents[1] / "packaging"
SPECS = sorted(PACKAGING.glob("*.spec"))

# ("../skills/*/SKILL.md", "skills") and the ROOT / "skills" / "*" / "x" form.
STRING_GLOB = re.compile(r'\(("(?:\.\./|[^"]*\*)[^"]*")\s*,\s*"')
JOINED_GLOB = re.compile(r'str\((ROOT(?:\s*/\s*"[^"]*")+)\)')


def _patterns(spec: Path) -> list[str]:
    text = spec.read_text(encoding="utf-8")
    found = [m.group(1).strip('"') for m in STRING_GLOB.finditer(text) if "*" in m.group(1)]
    for match in JOINED_GLOB.finditer(text):
        parts = re.findall(r'"([^"]*)"', match.group(1))
        if any("*" in part for part in parts):
            found.append(str(Path(*parts)))
    return found


def test_every_spec_exists() -> None:
    assert SPECS, "no build specs found"


def test_no_spec_names_a_glob_that_matches_nothing() -> None:
    empty: list[str] = []
    root = PACKAGING.parent
    for spec in SPECS:
        for pattern in _patterns(spec):
            # "../x" is written from inside packaging/; the ROOT-joined form is written
            # from the repository root.
            base = PACKAGING if pattern.startswith("..") else root
            if not glob.glob(str(base / pattern)):
                empty.append(f"{spec.name}: {pattern}")
    assert not empty, "a glob in a build spec matches nothing in this checkout: " + "; ".join(empty)
