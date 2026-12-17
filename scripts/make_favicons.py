"""The favicon and the app icons, from his own eye.

The source is the site's unmodified RGBA eye artwork, not the Windows tile
crop (which is opaque). Browser icons leave the area outside the eye clear.
Home Screen and installed-app icons use the existing brand ink so the OS never
has to choose a fill for them. The drawing, including the gold arc, is unchanged.

    python scripts/make_favicons.py
    python scripts/stamp_assets.py
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "docs" / "assets" / "brand" / "drishti-eye.png"

# The sizes the page asks for, and the two the manifest names.
FAVICONS = (16, 24, 32, 48)
GROUNDED = {180: "apple-touch-icon.png", 192: "icon-192.png", 512: "icon-512.png"}
ICO = FAVICONS
INK = (0x15, 0x1B, 0x2B)


def load() -> Image.Image:
    if not SOURCE.is_file():
        sys.exit(f"{SOURCE.relative_to(ROOT)} is missing. Nothing was written.")
    image = Image.open(SOURCE).convert("RGBA")
    alpha = image.getchannel("A")
    bounds = alpha.getbbox()
    if not bounds or alpha.getextrema()[0] != 0:
        sys.exit("The eye artwork has no transparent margin. Nothing was written.")
    return image.crop(bounds)


def square(image: Image.Image, size: int, ground: tuple[int, int, int] | None = None) -> Image.Image:
    """Fit the complete drawing inside a centred safe area without stretching it."""
    margin = max(1, round(size * (0.16 if ground else 0.065)))
    edge = size - 2 * margin
    factor = edge / max(image.size)
    scaled = image.resize(
        (round(image.width * factor), round(image.height * factor)), Image.Resampling.LANCZOS
    )
    canvas = Image.new("RGBA", (size, size), (*ground, 255) if ground else (0, 0, 0, 0))
    canvas.alpha_composite(scaled, ((size - scaled.width) // 2, (size - scaled.height) // 2))
    return canvas.convert("RGB") if ground else canvas


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the favicon and app icons from his eye.")
    parser.add_argument("--out", default=str(ROOT / "docs" / "assets"), help="where to write them")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    source = load()

    for size in FAVICONS:
        path = out / f"favicon-{size}.png"
        square(source, size).save(path)
        print(f"wrote {path} ({size}x{size})")

    for size, name in GROUNDED.items():
        path = out / name
        square(source, size, INK).save(path)
        print(f"wrote {path} ({size}x{size}, ink ground)")

    frames = [square(source, size) for size in ICO]
    path = out / "favicon.ico"
    frames[-1].save(path, format="ICO", sizes=[(size, size) for size in ICO], append_images=frames[:-1])
    print(f"wrote {path} ({', '.join(str(size) for size in ICO)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
