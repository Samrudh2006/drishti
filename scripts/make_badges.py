#!/usr/bin/env python3
"""The README's three badges, drawn in the brand palette and nothing else.

    python scripts/make_badges.py

Ink #1D1B19, Cream #FBF1DE, Marigold #E9A13B. No fourth colour, no gradient, no
external image service: the badges are files in this repository, so they render
the same for anyone who opens the README offline.
"""

from __future__ import annotations

from pathlib import Path
from drishti.pill.palette import CREAM as _CREAM, INK as _INK, MARIGOLD as _MARIGOLD

OUT = Path(__file__).resolve().parent.parent / "assets" / "brand" / "badges"


# The one ink, from the pill's palette: this script does not carry a copy of it.
INK = _INK
CREAM = _CREAM
MARIGOLD = _MARIGOLD
FONT = "ui-sans-serif, -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"

# (file, text, background, foreground, border)
BADGES = [
    ("badge-pre-alpha.svg", "pre-alpha", MARIGOLD, INK, None),
    ("badge-windows.svg", "Windows", INK, CREAM, None),
    ("badge-mit.svg", "MIT licence", CREAM, INK, INK),
    # No number: a README image cannot read the API at render time, and a
    # count that is refreshed by hand goes stale silently. A link cannot be
    # wrong.
    ("badge-github.svg", "GitHub", CREAM, INK, INK),
]

HEIGHT = 20
FONT_SIZE = 11.5
PADDING = 9


def badge(text: str, background: str, foreground: str, border: str | None) -> str:
    width = round(len(text) * FONT_SIZE * 0.62) + PADDING * 2
    stroke = f' stroke="{border}" stroke-width="1"' if border else ""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{HEIGHT}" '
        f'viewBox="0 0 {width} {HEIGHT}" role="img" aria-label="{text}">'
        f'<rect x="0.5" y="0.5" width="{width - 1}" height="{HEIGHT - 1}" rx="4" '
        f'fill="{background}"{stroke}/>'
        f'<text x="{width / 2}" y="{HEIGHT / 2 + 4}" text-anchor="middle" '
        f'font-family="{FONT}" font-size="{FONT_SIZE}" font-weight="600" '
        f'fill="{foreground}">{text}</text>'
        "</svg>\n"
    )


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, text, background, foreground, border in BADGES:
        path = OUT / name
        path.write_text(badge(text, background, foreground, border), encoding="utf-8")
        print(f"wrote {path.relative_to(OUT.parents[2])} ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
