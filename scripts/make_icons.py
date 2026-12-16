"""Build the Windows icon from the brand assets, at the sizes Windows asks for.

Windows picks a different image per context - 16 in the title bar, 24 in some menus,
32 in the taskbar at 100%, 48 on the desktop, 256 in the file explorer's large view -
and a single downscaled image looks blurred at the small sizes. So this script:

* takes the **drawn** 16 and 24 frames when the brand folder has them, because a
  hand-drawn 16-pixel icon is not the same thing as a 256 shrunk to 16;
* downscales the largest available frame, with a good filter, for the rest;
* writes one .ico carrying every size, which PyInstaller and the installer both take.

    python scripts/make_icons.py --brand /downloads/drishti-peak --out packaging/icons

If the brand folder is not there, nothing is invented: the script says what it
looked for and stops.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image

SIZES = (16, 24, 32, 48, 64, 128, 256)

# Sizes the brand draws per grid instead of shrinking the master. A hand-cut 16 is
# not a 1024 divided by 64: the second peak disappears at 16 if it is.
DRAWN = (16, 24, 32, 48)

# The ground for the app icon. Marigold wins in a crowded dock, which is where an
# app icon lives; cream stays the page ground.
GROUNDS = ("marigold", "ink", "cream")
# Names the brand folder may use for a frame at a given size.
def candidates(folder: Path, size: int) -> list[Path]:
    """Every name the brand folder may use for a frame at this size, best first."""
    names: list[Path] = []
    for ground in GROUNDS:
        names += [
            folder / f"app-icon-{ground}-{size}.png",
            folder / f"app-icon-{ground}-{size}x{size}.png",
        ]
    names += [
        folder / f"app-icon-{size}.png",
        folder / f"app-icon-{size}x{size}.png",
        folder / f"icon-{size}.png",
        folder / f"{size}.png",
        folder / f"{size}x{size}.png",
    ]
    return names


def find_frame(folder: Path, size: int) -> Path | None:
    for path in candidates(folder, size):
        if path.is_file():
            return path
    return None


def build(brand: Path, out: Path, *, name: str = "drishti") -> Path:
    """Write `<name>.ico` carrying every size, from the best frame for each."""
    source = brand / "png" / "app-icon"
    if not source.is_dir():
        source = brand
    if not source.is_dir():
        raise FileNotFoundError(f"no app-icon folder under {brand}")

    frames: dict[int, Image.Image] = {}
    drawn: list[int] = []
    for size in DRAWN:
        found = find_frame(source, size)
        if found is not None:
            frames[size] = Image.open(found).convert("RGBA").resize((size, size), Image.LANCZOS)
            drawn.append(size)

    largest = find_frame(source, 1024) or find_frame(source, 512) or find_frame(source, 256)
    if largest is None:
        pngs = sorted(source.glob("*.png"), key=lambda path: path.stat().st_size, reverse=True)
        largest = pngs[0] if pngs else None
    if largest is None:
        raise FileNotFoundError(f"no PNG frames in {source}")

    base = Image.open(largest).convert("RGBA")
    for size in SIZES:
        if size in frames:
            continue
        frames[size] = base.resize((size, size), Image.LANCZOS)

    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{name}.ico"
    ordered = [frames[size] for size in SIZES]
    ordered[-1].save(target, format="ICO", sizes=[(size, size) for size in SIZES], append_images=ordered[:-1])
    print(f"wrote {target}")
    print("sizes: " + ", ".join(str(size) for size in SIZES))
    print("drawn (not downscaled): " + (", ".join(str(size) for size in drawn) or "none found"))
    print(f"largest frame used for the rest: {largest.name}")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="build the Windows .ico from the brand assets")
    parser.add_argument("--brand", default="/downloads/drishti-peak")
    parser.add_argument("--out", default="packaging/icons")
    parser.add_argument("--name", default="drishti")
    args = parser.parse_args(argv)
    try:
        build(Path(args.brand), Path(args.out), name=args.name)
    except FileNotFoundError as exc:
        print(f"could not build the icon: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
