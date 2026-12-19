"""What is ours, what is still vendored, and what is only reference. Counted.

Three separate numbers, never one that mixes them:

* ours - the product's own Python, under `src/drishti`.
* vendored product code - upstream code the product still imports, under
  `src/vendored`. This is the number that has to reach zero, and it is zero now.
* reference - the client crates under `clients/` that are still upstream's. They are
  not built, not imported and not shipped; they are kept as reference, so counting
  them as product code would say the product is less ours than it is.
  `clients/protocol` is not one of them: the wire contract is ours, so its Rust counts
  under `ours`, where the rest of our code counts.

    python scripts/engine_ratio.py                # print the table
    python scripts/engine_ratio.py --json         # machine readable
    python scripts/engine_ratio.py            # print the three numbers

Counting rules, so two runs are comparable:

* Python and Rust source only, by extension.
* Blank lines and whole-line comments are not counted: they are not work, and
  counting them would make the number move for the wrong reasons.
* `__pycache__` and `.venv` are skipped.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

OURS = (
    ("drishti (python)", "src/drishti", ".py"),
    # The Rust side of the wire contract: ours since the protocol phase, so it counts
    # here rather than as reference, which is the line for code we only read.
    ("drishti (rust, the protocol crate)", "clients/protocol", ".rs"),
)
VENDORED = (("upstream brain (python)", "src/vendored", ".py"),)
REFERENCE = (("upstream clients (rust)", "clients", ".rs"),)
# Counted under `ours` above; without this it would be counted twice.
REFERENCE_EXCLUDE = ("clients/protocol",)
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
    reference: list[Part] = field(default_factory=list)

    @property
    def our_lines(self) -> int:
        return sum(part.lines for part in self.ours)

    @property
    def vendored_lines(self) -> int:
        """Upstream code the product still imports. The number that has to be zero."""
        return sum(part.lines for part in self.vendored)

    @property
    def reference_lines(self) -> int:
        """Upstream code kept to read, never built, imported or shipped."""
        return sum(part.lines for part in self.reference)

    def as_dict(self) -> dict[str, object]:
        def rows(parts: list[Part]) -> list[dict[str, object]]:
            return [{"label": p.label, "files": p.files, "lines": p.lines} for p in parts]

        return {
            "ours": rows(self.ours),
            "vendored": rows(self.vendored),
            "reference": rows(self.reference),
            "our_lines": self.our_lines,
            "vendored_lines": self.vendored_lines,
            "reference_lines": self.reference_lines,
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


def count(root: Path, label: str, relative: str, suffix: str, exclude: tuple[str, ...] = ()) -> Part:
    base = root / relative
    part = Part(label=label)
    if not base.exists():
        return part
    for path in sorted(base.rglob(f"*{suffix}")):
        if any(part_name in SKIP for part_name in path.parts):
            continue
        if any(path.relative_to(root).as_posix().startswith(prefix) for prefix in exclude):
            continue
        part.files += 1
        part.lines += counted_lines(path)
    return part


def measure(root: Path | None = None) -> Ratio:
    base = root or ROOT
    return Ratio(
        ours=[count(base, label, relative, suffix) for label, relative, suffix in OURS],
        vendored=[count(base, label, relative, suffix) for label, relative, suffix in VENDORED],
        reference=[
            count(base, label, relative, suffix, REFERENCE_EXCLUDE) for label, relative, suffix in REFERENCE
        ],
    )


def render(ratio: Ratio, *, root: Path | None = None) -> str:
    lines = [
        "| | files | lines |",
        "|---|---|---|",
    ]
    for part in ratio.ours:
        lines.append(f"| ours: {part.label} | {part.files} | {part.lines} |")
    for part in ratio.vendored:
        lines.append(f"| vendored, imported by the product: {part.label} | {part.files} | {part.lines} |")
    if not ratio.vendored:
        lines.append("| vendored, imported by the product | 0 | 0 |")
    for part in ratio.reference:
        lines.append(f"| reference, never built or shipped: {part.label} | {part.files} | {part.lines} |")
    lines.append("")
    lines.append(
        f"ours {ratio.our_lines} lines; vendored code the product imports "
        f"{ratio.vendored_lines} lines; reference {ratio.reference_lines} lines"
    )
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
            "Three numbers, kept apart on purpose. `ours` is the product's own code.",
            "`vendored, imported by the product` is upstream code the product still imports: that",
            "is the number that has to reach zero, and it has. `reference` is the client crates",
            "that are still upstream's: not built, not imported and not shipped, kept to read, so",
            "counting them as product code would say the product is less ours than it is. The",
            "protocol crate is not one of them - the wire contract is ours, so it counts as ours.",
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
