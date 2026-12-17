"""How much of each product module is still upstream's text, measured not asserted.

docs/ATTRIBUTION.md states one number for this: how many modules under
`src/drishti` carry upstream code at 50 percent or more, and how many at 90
percent or more. This script is the way that number is produced, so a reader can
run it and get the same answer instead of trusting a sentence.

    python scripts/engine_containment.py --upstream /path/to/upstream-checkout
    python scripts/engine_containment.py --upstream /path/to/upstream-checkout --json
    python scripts/engine_containment.py --upstream DIR --list

The rule, in words:

* Upstream is the pinned commit's Python source: every `.py` file in the package
  the checkout carries (the single package under its `src/`, or `--package` when a
  checkout carries more than one), at the commit docs/PINNED.txt names.
* Both sides are read as token streams, not lines: comments, blank lines and
  layout do not count, so reformatting never moves the number. Names, numbers,
  strings and operators are the tokens.
* A module's containment is the share of its own ten-token windows (shingles)
  that also occur anywhere in the pinned commit's Python source. Ten tokens is
  long enough that a common idiom does not match by accident and short enough
  that a rewritten function still shows what was kept.
* Package `__init__.py` files are not counted: several are empty or a bare
  re-export, so they say nothing about how much code is upstream's.
* A module with fewer than ten tokens has no window to measure and is counted
  as carrying none of upstream's text.

The file-by-file truth is still a diff against the pinned commit; this number
answers only "how many modules are still mostly theirs".
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRODUCT = Path("src/drishti")
SHINGLE = 10
SKIP = {"__pycache__", ".venv", ".git"}

_KEEP = {
    tokenize.NAME,
    tokenize.NUMBER,
    tokenize.STRING,
    tokenize.OP,
    tokenize.FSTRING_START,
    tokenize.FSTRING_MIDDLE,
    tokenize.FSTRING_END,
}


def tokens_of(text: str) -> list[str]:
    """The token strings that carry meaning, comments and layout dropped."""
    out: list[str] = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type in _KEEP:
                out.append(tok.string)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return out
    return out


def shingles(tokens: list[str]) -> set[tuple[str, ...]]:
    if len(tokens) < SHINGLE:
        return set()
    return {tuple(tokens[i : i + SHINGLE]) for i in range(len(tokens) - SHINGLE + 1)}


def python_files(base: Path) -> list[Path]:
    if not base.is_dir():
        return []
    return sorted(p for p in base.rglob("*.py") if not any(part in SKIP for part in p.parts))


def package_root(checkout: Path, package: str = "") -> Path:
    """The Python package inside a checkout of the pinned commit.

    A checkout carries its package under `src/`; naming it with `--package` settles
    the case where a tree carries more than one, and a checkout that is the package
    itself is taken as it stands.
    """
    if package:
        candidate = checkout / package
        if not candidate.is_dir():
            raise SystemExit(f"no package at {candidate}")
        return candidate
    under_src = checkout / "src"
    if under_src.is_dir():
        found = sorted(p for p in under_src.iterdir() if p.is_dir() and any(p.rglob("*.py")))
        if len(found) == 1:
            return found[0]
        if found:
            raise SystemExit(f"{under_src} carries more than one package: name one with --package")
    return checkout


def upstream_windows(root: Path) -> set[tuple[str, ...]]:
    seen: set[tuple[str, ...]] = set()
    for path in python_files(root):
        seen |= shingles(tokens_of(path.read_text(encoding="utf-8", errors="replace")))
    return seen


def measure(upstream_root: Path, product_root: Path) -> dict[str, object]:
    windows = upstream_windows(upstream_root)
    if not windows:
        raise SystemExit(f"no upstream Python found under {upstream_root}")
    rows: list[dict[str, object]] = []
    for path in python_files(product_root / PRODUCT):
        if path.name == "__init__.py":
            continue
        mine = shingles(tokens_of(path.read_text(encoding="utf-8", errors="replace")))
        share = (len(mine & windows) / len(mine)) if mine else 0.0
        rows.append(
            {
                "path": str(path.relative_to(product_root)),
                "tokens": len(mine) + SHINGLE - 1 if mine else 0,
                "shingles": len(mine),
                "shared": len(mine & windows),
                "share": round(share, 4),
                "identical": False,
            }
        )
    # A byte-identical file is worth naming separately: it is a copy, not a
    # rewrite that happens to keep upstream's sentences.
    for row in rows:
        rel = str(row["path"])[len(str(PRODUCT)) + 1 :]
        candidate = upstream_root / rel
        mine = product_root / str(row["path"])
        row["identical"] = candidate.is_file() and candidate.read_bytes() == mine.read_bytes()
    rows.sort(key=lambda r: (-float(r["share"]), str(r["path"])))
    at_50 = [r for r in rows if float(r["share"]) >= 0.50]
    at_90 = [r for r in rows if float(r["share"]) >= 0.90]
    return {
        "shingle": SHINGLE,
        "files": len(rows),
        "at_50": len(at_50),
        "at_90": len(at_90),
        "identical": [r["path"] for r in rows if r["identical"]],
        "rows": rows,
    }


def render(result: dict[str, object]) -> str:
    rows = result["rows"]
    assert isinstance(rows, list)
    lines = [
        f"{result['files']} modules under {PRODUCT} measured, ten-token windows",
        f"{result['at_50']} at 50 percent or more of upstream's text",
        f"{result['at_90']} at 90 percent or more",
        f"{len(result['identical'])} byte-identical to the pinned commit",
    ]
    if result["identical"]:
        lines.append("")
        for path in result["identical"]:
            lines.append(f"  identical: {path}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="measure how much of each module is still upstream's")
    parser.add_argument("--upstream", required=True, help="checkout of the pinned upstream commit")
    parser.add_argument("--root", default="", help="count this product tree instead of the repository")
    parser.add_argument("--package", default="", help="the package inside the checkout, when it carries more than one")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--list", action="store_true", help="print every module with its share")
    args = parser.parse_args(argv)
    checkout = Path(args.upstream).resolve()
    result = measure(package_root(checkout, args.package), Path(args.root).resolve() if args.root else ROOT)
    if args.json:
        print(json.dumps(result, indent=1))
    else:
        print(render(result))
        if args.list:
            print("")
            for row in result["rows"]:
                print(f"{float(row['share']) * 100:6.1f}%  {row['path']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
