#!/usr/bin/env python3
"""Draw the social card: 1200x630, the Peak lockup, one line, the site address.

    python scripts/make_social_card.py

It is the og:image on the site and the picture a link preview shows, so it uses
the same three colours and the same lockup as the README and nothing else.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "assets" / "og.png"
LOCKUP = ROOT / "assets" / "brand" / "png" / "lockup" / "lockup-horizontal-mono-cream-2x.png"

W, H = 1200, 630
INK = (21, 27, 43)
CREAM = (251, 241, 222)
MARIGOLD = (233, 161, 59)

SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
SANS_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"

LINE = "A voice and screen agent for Windows. You talk, it looks, it does."
SITE = "samrudh2006.github.io/drishti"


def build() -> Image.Image:
    canvas = Image.new("RGB", (W, H), INK)
    d = ImageDraw.Draw(canvas)

    lockup = Image.open(LOCKUP).convert("RGBA")
    width = 470
    lockup = lockup.resize((width, round(lockup.height * width / lockup.width)), Image.LANCZOS)
    canvas.paste(lockup, (84, 92), lockup)

    d.line((84, 300, 84 + 96, 300), fill=MARIGOLD, width=6)

    font = ImageFont.truetype(SANS, 38)
    y = 336
    for line in ("A voice and screen agent for Windows.", "You talk, it looks, it does."):
        d.text((84, y), line, font=font, fill=CREAM)
        y += 52

    d.text((84, H - 92), SITE, font=ImageFont.truetype(MONO, 24), fill=MARIGOLD)
    d.text((W - 84, H - 92), "MIT  ·  Windows  ·  Telugu first", font=ImageFont.truetype(SANS, 20),
           fill=(251, 241, 222, 160), anchor="ra")
    return canvas


def main() -> None:
    image = build()
    image.save(OUT, optimize=True)
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size} bytes, {image.width}x{image.height})")


if __name__ == "__main__":
    main()
