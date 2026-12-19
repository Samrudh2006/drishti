"""Split pytest test modules into N chunks that together are every file, exactly once.

The local gate runs the suite in chunks so a single pytest process does not hold the
whole suite in memory and so a failure names a smaller set. The chunks were kept as
five hand-written lists, and by 19 December they covered 412 of 482 files: seventy
test files were in no chunk at all, which is how a stale test file stayed red in ci
while every local run was green.

This makes the split a function of the tree instead of a list somebody maintains, so
a new test file cannot sit outside the gate. Run it, then run the files it prints:

    python scripts/ci/split_suite.py --chunks 6 --write /tmp
    for f in /tmp/suite-chunk-*.txt; do python -m pytest $(cat "$f") -q; done

Files are dealt round-robin in sorted order. To run one shard in CI without shell
word splitting (including on Windows):

    python scripts/ci/split_suite.py --chunks 4 --run 1 -- -v -rs
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"


def every_test_file(tests: Path = TESTS) -> list[str]:
    """Every test module in the tree, sorted, as paths relative to the repository."""
    files = {*tests.rglob("test_*.py"), *tests.rglob("*_test.py")}
    return sorted(path.relative_to(ROOT).as_posix() for path in files)


def split(files: list[str], chunks: int) -> list[list[str]]:
    """The files dealt round-robin into `chunks` groups; every file in exactly one."""
    if chunks < 1:
        raise ValueError("a partition needs at least one chunk")
    groups: list[list[str]] = [[] for _ in range(chunks)]
    for position, name in enumerate(files):
        groups[position % chunks].append(name)
    return groups


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chunks", type=int, default=5)
    parser.add_argument("--write", default="", help="write suite-chunk-N.txt into this directory")
    parser.add_argument("--run", type=int, metavar="SHARD", help="run this 1-based shard in pytest")
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER, help="pytest options after --")
    args = parser.parse_args(argv)
    if args.run is not None and args.write:
        parser.error("--run and --write cannot be used together")
    if args.pytest_args and (args.run is None or args.pytest_args[0] != "--"):
        parser.error("extra pytest arguments require --run SHARD -- OPTIONS")
    if args.chunks < 1:
        parser.error("--chunks must be positive")

    files = every_test_file()
    groups = split(files, args.chunks)
    covered = [name for group in groups for name in group]
    if sorted(covered) != files:
        raise SystemExit("the partition does not cover every test file exactly once")

    if args.run is not None:
        if not 1 <= args.run <= args.chunks:
            parser.error("--run must be between 1 and --chunks")
        group = groups[args.run - 1]
        if not group:
            parser.error(f"shard {args.run} is empty")
        print(f"Shard {args.run}/{args.chunks}: {len(group)} of {len(files)} test files", flush=True)
        return subprocess.run(
            [sys.executable, "-m", "pytest", *args.pytest_args[1:], *group], cwd=ROOT, check=False
        ).returncode

    for number, group in enumerate(groups, start=1):
        line = " ".join(group)
        if args.write:
            target = Path(args.write) / f"suite-chunk-{number}.txt"
            target.write_text(line + "\n", encoding="utf-8")
            print(f"{target}: {len(group)} files")
        else:
            print(line)
    print(f"{len(files)} files in {len(groups)} chunks", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
