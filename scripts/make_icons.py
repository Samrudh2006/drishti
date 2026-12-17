"""Build the Windows icon from his eye, at the sizes Windows asks for.

Windows picks a different image per context - 16 in the title bar, 24 in some menus,
32 in the taskbar at 100%, 48 on the desktop, 256 in the file explorer's large view -
and a single downscaled image looks blurred at the small sizes.

The app icon is his drawing: the eye on its cream tile, the file the pill puts in its
own header (`src/drishti/pill/assets/drishti-tile.png`). Nothing is redrawn here and
nothing is upscaled; every frame is that drawing, or a crop of it, made smaller.

The 16 and 24 frames take `assets/icon/eye-tight.png`, the same drawing with the tile's
margin cropped away so the eye fills the frame. The whole tile at 16 pixels is a dark
blob - the pupil merges with the lid line and the lashes go - while the tight crop still
reads as his eye. The rest of the sizes carry the whole tile.

    python scripts/make_icons.py --out packaging/icons

If either drawing is missing, nothing is invented: the script says what it looked for
and stops.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image

SIZES = (16, 24, 32, 48, 64, 128, 256)

# Sizes that carry the tight crop instead of the whole tile: at 16 the tile alone is a
# blob, and at 24 the eye has to fill the frame to stay his eye rather than a smudge.
TIGHT = (16, 24)

# His drawings, in the tree. The tile is the app icon; the tight crop is the same eye
# with the margin taken off, shared with the pill's favicon.
TILE = Path("src/drishti/pill/assets/drishti-tile.png")
TIGHT_CROP = Path("assets/icon/eye-tight.png")


def build(out: Path, *, tile: Path = TILE, tight: Path = TIGHT_CROP, name: str = "drishti") -> Path:
    """Write `<name>.ico` carrying every size, from his drawing for each."""
    for path in (tile, tight):
        if not path.is_file():
            raise FileNotFoundError(f"no drawing at {path}")

    whole = Image.open(tile).convert("RGBA")
    close = Image.open(tight).convert("RGBA")

    frames: dict[int, Image.Image] = {}
    cropped: list[int] = []
    for size in SIZES:
        source = close if size in TIGHT else whole
        if size in TIGHT:
            cropped.append(size)
        frames[size] = source.resize((size, size), Image.LANCZOS)

    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{name}.ico"
    ordered = [frames[size] for size in SIZES]
    ordered[-1].save(target, format="ICO", sizes=[(size, size) for size in SIZES], append_images=ordered[:-1])
    print(f"wrote {target}")
    print("sizes: " + ", ".join(str(size) for size in SIZES))
    print("the tight crop: " + (", ".join(str(size) for size in cropped) or "none"))
    print(f"whole tile: {tile} ({whole.width}x{whole.height}); tight crop: {tight} ({close.width}x{close.height})")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="build the Windows .ico from his eye")
    parser.add_argument("--out", default="packaging/icons")
    parser.add_argument("--tile", default=str(TILE))
    parser.add_argument("--tight", default=str(TIGHT_CROP))
    parser.add_argument("--name", default="drishti")
    args = parser.parse_args(argv)
    try:
        build(Path(args.out), tile=Path(args.tile), tight=Path(args.tight), name=args.name)
    except FileNotFoundError as exc:
        print(f"could not build the icon: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
