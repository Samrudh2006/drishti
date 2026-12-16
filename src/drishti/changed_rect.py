"""Which part of the screen actually changed.

Skydive sends the changed region, not the whole frame, so the model is not
re-deciding because a cursor blinked. The brain already consumes this
(`brain/loop.py: _small_change`): a frame carrying a small `changed_rect` is
treated as "nothing that matters moved". What it has never received is the
rectangle itself, because the Windows client sends `changed_rect: null`.

This module is the algorithm the client needs, written in Python so it can be
tested here, with `patches/changed-rect.patch` holding the Rust call site.
"""

from __future__ import annotations

from typing import Sequence

from PIL import Image, ImageChops

BLOCK = 32          # pixels per comparison block, as capture stacks usually do
CELL_THRESHOLD = 6.0


def changed_rect(
    before: Image.Image,
    after: Image.Image,
    *,
    block: int = BLOCK,
    cell_threshold: float = CELL_THRESHOLD,
) -> list[int] | None:
    """The bounding box of the cells that changed, in `after`'s pixels.

    Returns [] when nothing changed, None when the two frames are not the same
    size (the capture region moved, so no rectangle can describe it).
    """
    if before.size != after.size:
        return None
    width, height = after.size
    if width < 2 or height < 2:
        return []
    block = max(1, int(block))
    grid = (max(1, width // block), max(1, height // block))
    a = before.convert("L").resize(grid, Image.Resampling.BOX)
    b = after.convert("L").resize(grid, Image.Resampling.BOX)
    diff = ImageChops.difference(a, b)
    cell_w, cell_h = grid
    min_x, min_y, max_x, max_y = cell_w, cell_h, -1, -1
    reader = getattr(diff, "get_flattened_data", None)
    values = list(reader() if reader is not None else diff.getdata())
    for gy in range(cell_h):
        for gx in range(cell_w):
            if float(values[gy * cell_w + gx]) >= cell_threshold:
                min_x = min(min_x, gx)
                max_x = max(max_x, gx)
                min_y = min(min_y, gy)
                max_y = max(max_y, gy)
    if max_x < 0:
        return []
    sx = width / float(cell_w)
    sy = height / float(cell_h)
    x0 = int(min_x * sx)
    y0 = int(min_y * sy)
    x1 = int(min((max_x + 1) * sx, width))
    y1 = int(min((max_y + 1) * sy, height))
    return [x0, y0, max(1, x1 - x0), max(1, y1 - y0)]


def is_small(rect: Sequence[int] | None, width: int, height: int, min_area: float = 0.004) -> bool:
    """The same rule the brain applies: small means smaller than min_area of the frame."""
    if rect is None:
        return False
    if len(rect) != 4:
        return False
    return rect[2] * rect[3] < min_area * width * height


def area_fraction(rect: Sequence[int] | None, width: int, height: int) -> float:
    if not rect or len(rect) != 4 or width <= 0 or height <= 0:
        return 0.0
    return (rect[2] * rect[3]) / float(width * height)


Rect = tuple[int, int, int, int]


def union(a: "list[int] | None", b: "list[int] | None") -> "list[int] | None":
    """The smallest rectangle covering both; None means "no rectangle"."""
    if a is None:
        return list(b) if b else None
    if b is None:
        return list(a)
    if not a:
        return list(b)
    if not b:
        return list(a)
    x0 = min(a[0], b[0])
    y0 = min(a[1], b[1])
    x1 = max(a[0] + a[2], b[0] + b[2])
    y1 = max(a[1] + a[3], b[1] + b[3])
    return [x0, y0, max(1, x1 - x0), max(1, y1 - y0)]


def clamp(rect: "list[int] | None", width: int, height: int) -> "list[int] | None":
    """Keep a rectangle inside the frame; empty when it lands outside."""
    if rect is None or len(rect) != 4:
        return rect
    x0 = max(0, min(width, rect[0]))
    y0 = max(0, min(height, rect[1]))
    x1 = max(0, min(width, rect[0] + rect[2]))
    y1 = max(0, min(height, rect[1] + rect[3]))
    if x1 <= x0 or y1 <= y0:
        return []
    return [x0, y0, x1 - x0, y1 - y0]


def from_dirty_rects(
    dirty: "list[list[int]] | None",
    *,
    cursor: "list[int] | None" = None,
    width: int,
    height: int,
) -> "list[int] | None":
    """DXGI's dirty rectangles, unioned with the cursor.

    `dirty is None` means the capture backend could not report dirty rects at
    all - the caller must fall back to a pixel comparison. `dirty == []` means
    nothing changed, but the cursor still may have moved, and a moving cursor
    that the model never sees is how a click lands on the wrong thing.
    """
    if dirty is None:
        return None
    combined: "list[int] | None" = None
    for rect in dirty:
        combined = union(combined, clamp(rect, width, height))
    combined = union(combined, clamp(cursor, width, height) if cursor else None)
    return combined or []


def decide(
    before: "Image.Image | None",
    after: "Image.Image",
    *,
    dirty: "list[list[int]] | None" = None,
    cursor: "list[int] | None" = None,
    block: int = BLOCK,
    cell_threshold: float = CELL_THRESHOLD,
) -> "list[int] | None":
    """The changed region: DXGI's word when it has one, a luma comparison otherwise.

    The cursor is unioned in either way. None only when the two frames cannot be
    compared at all (a different size, or no previous frame).
    """
    width, height = after.size
    if dirty is not None:
        return from_dirty_rects(dirty, cursor=cursor, width=width, height=height)
    if before is None:
        return None
    rect = changed_rect(before, after, block=block, cell_threshold=cell_threshold)
    if rect is None:
        return None
    return union(clamp(rect, width, height), clamp(cursor, width, height) if cursor else None) or []
