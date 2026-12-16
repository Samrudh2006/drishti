"""Render the pill's row marks from the brand artwork, at the sizes the pill draws.

The pill's marks are the product's own orbs, the same files the film uses
(docs/assets/brand/orb-<state>.svg), not a redraw of them. They are committed as
PNGs at the two sizes the pill draws: 14px at 100% and 28px at 200%. Rasterising
happens here, once, so the pill needs no SVG renderer at run time.

    python scripts/render_pill_marks.py        # needs ImageMagick's `convert`

Done is the confirm orb, running is the plan orb, failed is the error orb. Pending
is a dim ring drawn from shapes: the artwork has no dim state.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "docs" / "assets" / "brand"
OUT = ROOT / "src" / "drishti" / "pill" / "marks"
STATES = ("confirm", "plan", "error")
SIZES = (14, 28)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for state in STATES:
        source = ART / f"orb-{state}.svg"
        for size in SIZES:
            target = OUT / f"{state}-{size}.png"
            subprocess.run(
                ["convert", "-background", "none", "-density", "600", str(source), "-resize", f"{size}x{size}", str(target)],
                check=True,
            )
            print(f"{source.name} -> {target.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
