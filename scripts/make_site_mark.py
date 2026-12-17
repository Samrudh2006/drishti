"""The site's header and footer mark: his tile, without the tile.

`assets/brand/drishti-tile.png` is his artwork: the eye on its own white ground,
with the rounded-square ground baked into the pixels. The site's header and
footer show the mark on the page itself, so the ground has to go, and the glyph
has to sit inside its box with room on every side instead of being cropped by
the box's edge.

Nothing here redraws, recolours, rescales or retouches the eye. The only pixels
that change are the ground's: a flood fill from the canvas edge through
near-white, low-saturation pixels, which cannot reach the sclera or the
catchlight because the lid closes around them. Every other pixel keeps the exact
value he drew.

    python scripts/make_site_mark.py

Writes docs/assets/brand/drishti-eye.png, then run scripts/stamp_assets.py.
"""

from __future__ import annotations

import sys
from collections import deque
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "assets" / "brand" / "drishti-tile.png"
OUT = ROOT / "docs" / "assets" / "brand" / "drishti-eye.png"

# The ground is white with a faint warm cast (244-252 on every channel, one stray pixel at 231), and no
# colour in it). A pixel this bright and this grey is ground; anything with
# colour in it, or darker than this, is the eye.
GROUND_FLOOR = 220
GROUND_MAX_SAT = 14

# Clear space around the glyph, as a fraction of its width. The mark is 3:2, and
# its lid comes to a point at each end, so a tight box reads as a cut edge.
CLEAR = 0.12


def keyed(image: Image.Image) -> Image.Image:
    """The same pixels, with the ground the flood fill can reach set transparent."""
    width, height = image.size
    pixels = image.load()

    def ground(x: int, y: int) -> bool:
        r, g, b, a = pixels[x, y]
        if a < 40:
            return True  # already transparent: the tile's rounded corner
        return max(r, g, b) >= GROUND_FLOOR and (max(r, g, b) - min(r, g, b)) <= GROUND_MAX_SAT

    seen = bytearray(width * height)
    queue: deque[tuple[int, int]] = deque()

    def take(x: int, y: int) -> None:
        if not seen[y * width + x] and ground(x, y):
            seen[y * width + x] = 1
            queue.append((x, y))

    for x in range(width):
        take(x, 0)
        take(x, height - 1)
    for y in range(height):
        take(0, y)
        take(width - 1, y)

    while queue:
        x, y = queue.popleft()
        if x > 0:
            take(x - 1, y)
        if x + 1 < width:
            take(x + 1, y)
        if y > 0:
            take(x, y - 1)
        if y + 1 < height:
            take(x, y + 1)

    out = image.copy()
    target = out.load()
    for y in range(height):
        row = y * width
        for x in range(width):
            if seen[row + x]:
                r, g, b, _ = target[x, y]
                target[x, y] = (r, g, b, 0)
    return out


def main() -> int:
    image = Image.open(SRC).convert("RGBA")
    cleared = keyed(image)

    box = cleared.getchannel("A").getbbox()
    if box is None:
        print(f"{SRC} is empty after keying; nothing written", file=sys.stderr)
        return 1
    glyph = cleared.crop(box)
    gw, gh = glyph.size

    pad = max(1, round(gw * CLEAR))
    canvas = Image.new("RGBA", (gw + pad * 2, gh + pad * 2), (0, 0, 0, 0))
    canvas.alpha_composite(glyph, (pad, pad))
    canvas.save(OUT, optimize=True)

    print(f"glyph {gw}x{gh} from {box}, clear space {pad}px, canvas {canvas.size[0]}x{canvas.size[1]}")
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
