"""Frames, made small and cheap to compare: pure Pillow, no platform in here.

Three jobs, all of them about turning a screenshot into something the rest of the
loop can afford to look at:

* a size with its long edge capped and its shape kept,
* a JPEG for the model, and
* a small gray thumbnail that answers one question: did the screen move?

`ChangeGate` is that last question with a memory. It keeps a frame when the
thumbnail has moved far enough from the last frame it kept, and it also keeps one
every `heartbeat_s` even when nothing moved, so the model never works from a view
that has quietly gone stale. Dropped frames change nothing: the comparison is
always against the last frame that was actually kept, which is the only frame the
rest of the loop ever saw.
"""

from __future__ import annotations

import io

from PIL import Image, ImageChops, ImageStat

# The comparison size: small enough to be free, large enough that a menu opening
# in one corner still moves it.
THUMB = (96, 60)
# The encoder's default, chosen for a screenshot rather than a photograph.
JPEG_QUALITY = 70
# What "no previous frame" scores. Not a real difference, just past any threshold.
NO_COMPARISON = 255.0


def fit_size(width: int, height: int, max_edge: int) -> tuple[int, int]:
    """`width` by `height` with the long edge capped at `max_edge`.

    The shape is kept and a small image is never blown up: if the long edge is
    already within the cap, the size comes back unchanged. Each edge keeps at
    least one pixel, because a zero-width image is not an image.
    """
    long_edge = max(width, height)
    if long_edge <= max_edge:
        return width, height
    scale = max_edge / long_edge
    return max(1, round(width * scale)), max(1, round(height * scale))


def downscale(img: Image.Image, max_edge: int) -> Image.Image:
    """`img` capped at `max_edge`, or `img` itself when it already fits."""
    size = fit_size(img.width, img.height, max_edge)
    if size == img.size:
        return img
    return img.resize(size, Image.Resampling.BILINEAR)


def encode_jpeg(img: Image.Image, quality: int = JPEG_QUALITY) -> bytes:
    """`img` as JPEG bytes, in the RGB the format wants."""
    if img.mode != "RGB":
        img = img.convert("RGB")
    buffer = io.BytesIO()
    img.save(buffer, format="JPEG", quality=quality, optimize=False)
    return buffer.getvalue()


def thumbnail(img: Image.Image) -> Image.Image:
    """The gray `THUMB`-sized copy that `diff_score` compares.

    Gray first, then resized: a resize that has already mixed colour channels
    weights a red button and a blue one the same, which is not what the screen
    looks like to the person using it.
    """
    return img.convert("L").resize(THUMB, Image.Resampling.BILINEAR)


def diff_score(before: Image.Image | None, after: Image.Image) -> float:
    """How far apart two thumbnails are on average, 0..255.

    With nothing to compare against, the answer is `NO_COMPARISON`: everything is
    new, so the caller keeps the frame.
    """
    if before is None:
        return NO_COMPARISON
    return float(ImageStat.Stat(ImageChops.difference(before, after)).mean[0])


class ChangeGate:
    """Decide which frames are worth keeping.

    `threshold` is the score a frame has to reach to count as changed, on the
    0..255 scale `diff_score` answers in. `heartbeat_s` is how long a view may go
    without being refreshed even when nothing moved.
    """

    def __init__(self, threshold: float = 1.5, heartbeat_s: float = 2.0):
        self.threshold = threshold
        self.heartbeat_s = heartbeat_s
        self.last_thumb: Image.Image | None = None
        self.last_kept_t: float | None = None

    def check(self, img: Image.Image, t: float) -> tuple[bool, bool, float]:
        """Answer `(keep, changed, score)` for the frame `img` at time `t`.

        `keep` is why the frame goes on, `changed` is whether the screen moved,
        and the two are separate: the heartbeat keeps a frame without claiming
        anything changed.
        """
        thumb = thumbnail(img)
        score = diff_score(self.last_thumb, thumb)
        changed = score >= self.threshold
        stale = self.last_kept_t is None or (t - self.last_kept_t) >= self.heartbeat_s
        keep = changed or stale
        if keep:
            self.last_thumb = thumb
            self.last_kept_t = t
        return keep, changed, score
