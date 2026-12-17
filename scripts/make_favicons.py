"""The favicon and the app icons, from his own eye.

The source is `assets/icon/eye-tight.png`: his drawing, cropped tight, the same file
the Windows icon's 16 and 24 frames are built from. Nothing here draws an eye,
composes one or recolours one: the crop is opened and downscaled, and the manifest
pair and the Apple touch icon get the pill's ink ground behind them because those
two surfaces do not take transparency.

    python scripts/make_favicons.py

If the crop is not in the tree the script says what it looked for and stops. It does
not cut its own.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "assets" / "icon" / "eye-tight.png"

# The sizes the page asks for, and the two the manifest names.
FAVICONS = (16, 24, 32, 48)
GROUNDED = {180: "apple-touch-icon.png", 192: "icon-192.png", 512: "icon-512.png"}
ICO = (16, 32, 48)
INK = (0x15, 0x1B, 0x2B)


def load() -> Image.Image:
    if not SOURCE.is_file():
        sys.exit(
            f"{SOURCE.relative_to(ROOT)} is not in the tree. It is the tight crop of his eye that the "
            "Windows icon's 16 and 24 frames are cut from, and the favicon is built from the same file "
            "rather than a second crop. Nothing was written."
        )
    return Image.open(SOURCE).convert("RGBA")


def square(image: Image.Image, size: int, ground: tuple[int, int, int] | None = None) -> Image.Image:
    """His drawing at `size`, centred, on a ground or on nothing."""
    ink = image.getchannel("A").getbbox() or (0, 0, image.width, image.height)
    factor = min(size / (ink[2] - ink[0]), size / (ink[3] - ink[1]))
    scaled = image.resize(
        (max(1, round(image.width * factor)), max(1, round(image.height * factor))), Image.Resampling.LANCZOS
    )
    canvas = Image.new("RGBA", (size, size), (*ground, 255) if ground else (0, 0, 0, 0))
    left = round((size - scaled.width) / 2 - ink[0] * factor)
    top = round((size - scaled.height) / 2 - ink[1] * factor)
    canvas.alpha_composite(scaled, (left, top))
    return canvas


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
        print(f"wrote {path.relative_to(ROOT)} ({size}x{size})")

    for size, name in GROUNDED.items():
        path = out / name
        square(source, size, INK).save(path)
        print(f"wrote {path.relative_to(ROOT)} ({size}x{size}, ink ground)")

    frames = [square(source, size) for size in ICO]
    path = out / "favicon.ico"
    frames[-1].save(path, format="ICO", sizes=[(size, size) for size in ICO])
    print(f"wrote {path.relative_to(ROOT)} ({', '.join(str(size) for size in ICO)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
