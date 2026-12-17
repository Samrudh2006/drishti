"""Is this frame only the app it was supposed to be? A check a run can refuse on.

In Private mode the client is meant to send one app's windows at their screen
positions and black everywhere else. This module measures the frame it was given:
how much of it is lit outside the boxes the app is supposed to occupy. It is a
heuristic on one observed frame - a padded box, two percent tolerance - and not
proof that every frame is isolated; the enforcement is the client's own per-frame
window mask. What it buys is a run that stops instead of quietly capturing the
desktop.

`FrameGuard` is the same question asked per frame, with memory:

* the boxes belong to a frame size, because a capture crop can change size when
  the region changes, so boxes are kept per size and a size nobody has taught it
  yet is *held* rather than passed - the frame is dropped, `unknown` names the
  size, and the session can go and ask for that size's windows;
* held frames are counted against a clock, so a size that is never learned trips
  the guard instead of stalling the run for ever;
* a frame that fails against known boxes trips the guard, and everything after it
  is refused: the run is over, not paused;
* with no boxes at all, nothing passes. Fails closed.
"""

from __future__ import annotations

import time
from io import BytesIO
from typing import Any

from PIL import Image, ImageChops, ImageDraw

# A pixel above this gray level is content rather than a black desktop.
LIT = 24
# How much of a frame may be lit outside the app before a run refuses to continue.
MAX_LIT_OUTSIDE = 0.02

# How many frames a guard remembers for its log, and how long a frame of an
# unlearned size may be held before that counts as a failure.
LOG_FRAMES = 64
# JPEG bleeds a pixel or two at a mask edge, so each window is grown by this.
EDGE_PAD = 6


def _gray(jpeg: bytes) -> Image.Image:
    """The frame as the one channel the measurement needs."""
    with Image.open(BytesIO(jpeg)) as image:
        return image.convert("L")


def _lit(gray: Image.Image) -> Image.Image:
    """White where there is content, black where the desktop is empty."""
    return gray.point(lambda level: 255 if level > LIT else 0)


def lit_outside(jpeg: bytes, box: tuple[int, int, int, int]) -> float:
    """Share of lit pixels outside `box` (x0, y0, x1, y1) in frame pixels."""
    gray = _gray(jpeg)
    x0, y0, x1, y1 = box
    keep = Image.new("L", gray.size, 255)
    ImageDraw.Draw(keep).rectangle((x0, y0, x1, y1), fill=0)
    # The rectangle is inclusive (x0..x1, y0..y1) and clipped to the image, which
    # is what the draw call does: counting the box any other way would make the
    # share drift with the frame size.
    inside = max(0, min(x1, gray.width - 1) - max(x0, 0) + 1) * max(0, min(y1, gray.height - 1) - max(y0, 0) + 1)
    return ImageChops.multiply(_lit(gray), keep).histogram()[255] / max(1, gray.width * gray.height - inside)


def box_around(
    points: list[tuple[int, int, int, int]], margin_x: int = 60, margin_y: int = 80
) -> tuple[int, int, int, int]:
    """One box around element rects (x, y, w, h), with room for window chrome.

    The margins are not slack: an element's rect is its content, and the window
    around it - a title bar, a scrollbar - is part of the app that has to stay
    visible.
    """
    return (
        min(p[0] for p in points) - margin_x,
        min(p[1] for p in points) - margin_y,
        max(p[0] + p[2] for p in points) + margin_x,
        max(p[1] + p[3] for p in points) + margin_y,
    )


def _rects(rects: Any) -> list[list[int]]:
    """Only a list of four integers with a real area is a window rect."""
    return [list(map(int, r)) for r in rects if isinstance(r, list) and len(r) == 4 and r[2] > 0 and r[3] > 0]


def _lit_outside_rects(gray: Image.Image, rects: list[list[int]], pad: int = EDGE_PAD) -> float:
    """Share of lit pixels outside the union of window rects [x, y, w, h]."""
    keep = Image.new("L", gray.size, 255)
    draw = ImageDraw.Draw(keep)
    for x, y, width, height in rects:
        draw.rectangle((x - pad, y - pad, x + width + pad, y + height + pad), fill=0)
    outside = keep.histogram()[255]
    return ImageChops.multiply(_lit(gray), keep).histogram()[255] / max(1, outside)


def lit_outside_rects(jpeg: bytes, rects: list[list[int]], pad: int = EDGE_PAD) -> float:
    """`_lit_outside_rects` for a frame that is still JPEG bytes."""
    return _lit_outside_rects(_gray(jpeg), rects, pad)


class FrameGuard:
    """Per-frame privacy check: a frame passes only when it shows nothing lit
    outside the target app's windows at that frame size."""

    def __init__(self, rects: list[list[int]] | None = None, size: tuple[int, int] | None = None, limit: float = 0.005):
        self.limit = limit
        self.by_size: dict[tuple[int, int], list[list[int]]] = {}
        self.unknown: tuple[int, int] | None = None
        # Rects that hold for every size, which is how a bench drives this without
        # knowing the frame size in advance.
        self.any_size = _rects(rects or []) if size is None else []
        if size is not None:
            self.learn(size, rects or [])
        self.passed = 0
        self.blocked = 0  # failed the check against known rects; this trips the guard
        self.held = 0  # an unlearned frame size, waiting to be told its windows
        self.held_since: float | None = None  # the start of the current run of held frames
        self.max_held_s = 2.0
        self.tripped: str | None = None
        self.worst = 0.0
        self.log: list[tuple[int, int, float, bool]] = []  # (w, h, lit outside, passed)

    # -- what the owner asks -------------------------------------------------

    def held_too_long(self) -> bool:
        """Trip when the current run of held frames is older than the limit.

        Needed as its own question because held frames stop arriving: nothing else
        would notice that the run has been waiting for windows for a minute.
        """
        if not self.tripped and self.held_since is not None and time.monotonic() - self.held_since > self.max_held_s:
            self.tripped = f"frames held (unknown size) for over {self.max_held_s:g} s"
        return bool(self.tripped)

    def learn(self, size: Any, rects: Any) -> None:
        """Teach the guard a frame size and the windows it should show."""
        found = _rects(rects)
        if found and isinstance(size, (list, tuple)) and len(size) == 2:
            self.by_size[(int(size[0]), int(size[1]))] = found
            if self.unknown == tuple(size):
                self.unknown = None

    # -- one frame -----------------------------------------------------------

    def __call__(self, jpeg: bytes) -> bool:
        if self.tripped:
            self.blocked += 1
            return False
        gray = _gray(jpeg)
        size = gray.size
        rects = self.by_size.get(size) or self.any_size
        # Nothing to compare against is scored as everything lit: a frame with no
        # known windows has not been shown to be private.
        frac = _lit_outside_rects(gray, rects) if rects else 1.0
        ok = bool(rects) and frac <= self.limit
        if len(self.log) < LOG_FRAMES:
            self.log.append((size[0], size[1], round(frac, 4), ok))
        if not rects:
            return self._hold(size, time.monotonic())
        self.held_since = None
        self.worst = max(self.worst, frac)
        if ok:
            self.passed += 1
            return True
        self.blocked += 1
        self.tripped = f"{size[0]}x{size[1]} frame {frac:.2%} lit outside the target's windows"
        return False

    def _hold(self, size: tuple[int, int], now: float) -> bool:
        """Drop a frame whose size has no windows yet, and trip if that goes on."""
        self.unknown = size
        self.held += 1
        if self.held_since is None:
            self.held_since = now
        elif now - self.held_since > self.max_held_s:
            self.tripped = f"frames held (unknown size {size[0]}x{size[1]}) for over {self.max_held_s:g} s"
        return False


def check(jpeg: bytes, box: tuple[int, int, int, int], limit: float = MAX_LIT_OUTSIDE) -> None:
    """Raise unless the frame shows nothing lit outside `box`."""
    frac = lit_outside(jpeg, box)
    if frac > limit:
        raise RuntimeError(f"frame shows content outside the target app ({frac:.1%} lit); refusing to continue")
