"""How much of this repository is ours, counted rather than estimated.

The rewrite is feature by feature, so the number that matters is a ratio: lines in
our own code against lines in the vendored engine. It is counted from the files on
disk every time, never typed in by hand.

    python scripts/engine_ratio.py                # print the table
    python scripts/engine_ratio.py --json         # machine readable
    python scripts/engine_ratio.py --write docs/ENGINE-RATIO.md

Counting rules, so two runs are comparable:

* Python and Rust source only, by extension.
* Blank lines and whole-line comments are not counted: they are not work, and
  counting them would make the number move for the wrong reasons.
* `__pycache__` and `.venv` are skipped.
* The vendored engine is `src/vendored` (the Python brain) plus `clients/` (the Rust
  clients): both are upstream code, and both have to be replaced for the engine to be
  ours.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

OURS = (("drishti (python)", "src/drishti", ".py"),)
VENDORED = (
    ("upstream brain (python)", "src/vendored", ".py"),
    ("upstream clients (rust)", "clients", ".rs"),
)
SKIP = {"__pycache__", ".venv", ".git", "target", "node_modules"}


@dataclass
class Part:
    label: str
    files: int = 0
    lines: int = 0


@dataclass
class Ratio:
    ours: list[Part] = field(default_factory=list)
    vendored: list[Part] = field(default_factory=list)

    @property
    def our_lines(self) -> int:
        return sum(part.lines for part in self.ours)

    @property
    def vendored_lines(self) -> int:
        return sum(part.lines for part in self.vendored)

    @property
    def percent_ours(self) -> float:
        total = self.our_lines + self.vendored_lines
        return round(100.0 * self.our_lines / total, 1) if total else 0.0

    def as_dict(self) -> dict[str, object]:
        return {
            "ours": [{"label": part.label, "files": part.files, "lines": part.lines} for part in self.ours],
            "vendored": [
                {"label": part.label, "files": part.files, "lines": part.lines} for part in self.vendored
            ],
            "our_lines": self.our_lines,
            "vendored_lines": self.vendored_lines,
            "percent_ours": self.percent_ours,
        }


def counted_lines(path: Path) -> int:
    """Lines that are code: not blank, not a whole-line comment."""
    total = 0
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 0
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith(("#", "//", "/*", "*", "*/", "--")):
            continue
        total += 1
    return total


def count(root: Path, label: str, relative: str, suffix: str) -> Part:
    base = root / relative
    part = Part(label=label)
    if not base.exists():
        return part
    for path in sorted(base.rglob(f"*{suffix}")):
        if any(part_name in SKIP for part_name in path.parts):
            continue
        part.files += 1
        part.lines += counted_lines(path)
    return part


def measure(root: Path | None = None) -> Ratio:
    base = root or ROOT
    return Ratio(
        ours=[count(base, label, relative, suffix) for label, relative, suffix in OURS],
        vendored=[count(base, label, relative, suffix) for label, relative, suffix in VENDORED],
    )


def render(ratio: Ratio, *, root: Path | None = None) -> str:
    lines = [
        "| | files | lines |",
        "|---|---|---|",
    ]
    for part in ratio.ours:
        lines.append(f"| ours: {part.label} | {part.files} | {part.lines} |")
    for part in ratio.vendored:
        lines.append(f"| vendored: {part.label} | {part.files} | {part.lines} |")
    lines.append("")
    lines.append(f"ours {ratio.our_lines} lines, vendored {ratio.vendored_lines} lines, "
                 f"{ratio.percent_ours}% ours")
    return "\n".join(lines)


def markdown(ratio: Ratio, *, root: Path | None = None) -> str:
    return "\n".join(
        [
            "# How much of the engine is ours",
            "",
            "Counted from the files on disk by `scripts/engine_ratio.py`: Python and Rust",
            "source, blank lines and whole-line comments excluded. Do not edit these numbers",
            "by hand - run the script with `--write`.",
            "",
            render(ratio, root=root),
            "",
            "The vendored engine is the upstream Python brain plus its Rust clients. Both have to",
            "be replaced for the engine to be ours, so both are in the denominator. The ratio",
            "only moves when a vendored module is replaced by ours, and the commit that does it",
            "deletes the vendored file in the same change.",
            "",
        ]
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="count how much of the engine is ours")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--write", default="", help="write a markdown file with the numbers")
    parser.add_argument("--root", default="", help="count this tree instead of the repository")
    args = parser.parse_args(argv)

    ratio = measure(Path(args.root) if args.root else None)
    if args.write:
        target = Path(args.write)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(markdown(ratio), encoding="utf-8")
        print(f"wrote {target}")
    if args.json:
        print(json.dumps(ratio.as_dict(), indent=1))
    else:
        print(render(ratio))
    return 0


if __name__ == "__main__":
    sys.exit(main())
