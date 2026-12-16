#!/usr/bin/env python3
"""How much of this repository is the vendored engine, and how much is ours.

Prints the numbers the README and the release notes quote, from the files git
actually tracks, so anyone can recount them instead of trusting the text.

    python scripts/engine_ratio.py

The definition, because a ratio is meaningless without one:

* Only source files count: .py, .rs, .sh, .ps1, .bat. Documentation, JSON,
  TOML, SVG and images are not code and are not counted.
* A line counts if it is code: blank lines and comment-only lines are removed.
* The engine is the vendored freefall tree: `src/freefall`, `clients` and
  `protocol`, exactly as pinned in PINNED.txt.
* Ours is everything else we wrote, tests included. Tests are our work, so they
  count on our side of the ledger, not the engine's.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ENGINE = ("src/freefall", "clients", "protocol")
SOURCE = {".py", ".rs", ".sh", ".ps1", ".bat"}
COMMENT = {".py": "#", ".sh": "#", ".ps1": "#", ".rs": "//", ".bat": "REM"}


def tracked() -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], capture_output=True, check=True, text=True
    ).stdout
    paths = [Path(p) for p in out.split("\0") if p]
    return [p for p in paths if p.suffix.lower() in SOURCE]


def code_lines(path: Path) -> int:
    """Source lines, with blank lines and comment-only lines removed."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return 0
    marker = COMMENT.get(path.suffix.lower(), "#")
    count = 0
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith(marker) or stripped.startswith("//") or stripped.startswith("/*"):
            continue
        count += 1
    return count


def measure(paths: list[Path]) -> tuple[int, int]:
    return len(paths), sum(code_lines(p) for p in paths)


def main() -> int:
    paths = tracked()
    engine = [p for p in paths if any(str(p).startswith(e + "/") for e in ENGINE)]
    ours = [p for p in paths if p not in engine]
    engine_files, engine_lines = measure(engine)
    our_files, our_lines = measure(ours)
    total = engine_lines + our_lines
    if total == 0:
        print("no source files found; run this from the repository root", file=sys.stderr)
        return 1

    print("Lines of code, blank and comment-only lines removed.")
    print("Engine: src/freefall, clients, protocol (vendored freefall, MIT).")
    print("Ours: everything else, tests included.")
    print()
    print(f"  engine  {engine_lines:>7,} lines in {engine_files:>3} files  ({100 * engine_lines / total:.1f}%)")
    print(f"  ours    {our_lines:>7,} lines in {our_files:>3} files  ({100 * our_lines / total:.1f}%)")
    print(f"  total   {total:>7,} lines in {engine_files + our_files:>3} files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
