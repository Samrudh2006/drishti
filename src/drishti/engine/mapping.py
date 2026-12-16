"""A pixel in the screenshot, and the point on the display it stands for.

The model answers in screenshot pixels; the platform moves a pointer in global
display points, where the main display's top-left is the origin, Y grows downwards,
and a display to the left has a negative origin. Retina is why this exists at all: a
2000-pixel-wide screenshot of a 1000-point-wide display must map to points, never to
backing pixels, or every click lands at half the distance it should.

Pure arithmetic, so it is pinned by tests rather than by looking at a screen.

`Frame` and `DisplayGeometry` are still the vendored shapes - they are the next small
item on the replacement list, and this module reads only their fields.
"""

from __future__ import annotations

from dataclasses import dataclass

from drishti.engine.types import DisplayGeometry, Frame


@dataclass(frozen=True)
class Mapping:
    """The conversion for one screenshot of one display."""

    shot_w: int
    shot_h: int
    origin_x: float
    origin_y: float
    width_pt: float
    height_pt: float
    display_id: int = 0

    @classmethod
    def for_frame(cls, frame: Frame) -> Mapping:
        """The mapping for a captured frame, or the frame's own size with no display.

        A frame with no display geometry is a screenshot of something that is its own
        display: the arithmetic then maps pixels to points one for one, which is the
        honest answer when nothing told us otherwise.
        """
        display = frame.display or DisplayGeometry(0, 0.0, 0.0, float(frame.width), float(frame.height), 1.0)
        return cls(
            frame.width, frame.height, display.x, display.y, display.width_pt, display.height_pt, display.display_id
        )

    def to_global(self, x: float, y: float) -> tuple[float, float]:
        """A screenshot pixel as a global point: the middle of that pixel, clamped in."""
        x = min(max(x, 0), self.shot_w - 1)
        y = min(max(y, 0), self.shot_h - 1)
        global_x = self.origin_x + (x + 0.5) * self.width_pt / self.shot_w
        global_y = self.origin_y + (y + 0.5) * self.height_pt / self.shot_h
        return round(global_x, 1), round(global_y, 1)

    def to_shot(self, gx: float, gy: float) -> tuple[int, int] | None:
        """A global point as a screenshot pixel, or None when it is off this display."""
        local_x, local_y = gx - self.origin_x, gy - self.origin_y
        if not (0 <= local_x < self.width_pt and 0 <= local_y < self.height_pt):
            return None
        return int(local_x * self.shot_w / self.width_pt), int(local_y * self.shot_h / self.height_pt)

    def scale_delta(self, dx: float, dy: float) -> tuple[float, float]:
        """A scroll amount in screenshot pixels as the same amount in points."""
        return dx * self.width_pt / self.shot_w, dy * self.height_pt / self.shot_h
