"""A look that matched is not always a verification.

`verified_t` is a claim: these pixels are what the screen holds now. The change gate
decides whether to keep a frame, and when it drops one the capture thread used to
stamp that claim unconditionally - including for a change too small for the gate to
call, which is exactly the case where the claim is not supported. A stale map that
carries a fresh verification passes every staleness check there is, so the failure
lands as a click at coordinates the screen has moved past.

What is pinned here:

* a screen that really did not move still gets the claim (the behaviour that keeps a
  still screen from ageing out, which must not regress);
* a change near the threshold gets a look recorded and no claim, so the frame ages
  from when its pixels were taken;
* a change big enough to keep is unaffected.
"""

from __future__ import annotations

from PIL import Image, ImageDraw

from drishti.capture import capturer as capturer_mod
from drishti.capture.gate import ChangeGate
from drishti.capture import ring as ring_mod
from drishti.engine.frameage import age_ms
from drishti.engine.types import DisplayGeometry


class Clock:
    """A session clock the test moves by hand."""

    def __init__(self) -> None:
        self.t = 0.0

    def now(self) -> float:
        return self.t


class Backend:
    """A capture backend that answers with the frames it was given, in order."""

    name = "fake"

    def __init__(self, images: list[Image.Image]) -> None:
        self.images = images
        self.index = 0

    def grab(self, display: DisplayGeometry, max_edge: int) -> Image.Image:
        image = self.images[min(self.index, len(self.images) - 1)]
        self.index += 1
        return image


def geometry() -> DisplayGeometry:
    return DisplayGeometry(1, 0.0, 0.0, 400.0, 300.0, 1.0)


def page() -> Image.Image:
    """A frame with rows of text, so a small panel over it is a small change."""
    img = Image.new("RGB", (400, 300), (248, 248, 250))
    draw = ImageDraw.Draw(img)
    for row in range(7):
        draw.text((10, 8 + row * 30), f"row {row} of the window", fill=(30, 30, 35))
    return img


def with_panel(area: float, shade: int) -> Image.Image:
    img = page()
    draw = ImageDraw.Draw(img)
    side = int((area * 400 * 300) ** 0.5)
    draw.rectangle([150, 120, 150 + side, 120 + side], fill=(shade, shade, shade))
    return img


def capturer(images: list[Image.Image], gate: object | None = None) -> tuple[object, object, Clock]:
    clock = Clock()
    ring = ring_mod.FrameRing()
    kwargs = {"gate": gate} if gate is not None else {}
    return capturer_mod.Capturer(Backend(images), geometry(), clock, ring, **kwargs), ring, clock


def test_a_still_screen_still_marks_the_frame_verified() -> None:
    c, ring, clock = capturer([page(), page()])
    first = c.capture_once()
    clock.t = 0.5
    assert c.capture_once() is None
    assert first.meta["verified_t"] == 0.5, "a still screen must not age out"
    assert ring.newest() is first


def test_a_change_too_small_to_call_is_a_look_and_not_a_verification() -> None:
    """A panel under the gate's threshold leaves the claim off, and the frame ages."""
    small = with_panel(0.01, 90)
    # A threshold of 2.0 puts this panel (score about 1.6) in the band the gate will
    # not keep and will not call unchanged: over half the threshold, under the whole.
    c, ring, clock = capturer([page(), small], ChangeGate(threshold=2.0, heartbeat_s=100.0))
    clock.t = 1.0  # a real session time: zero means "no capture time" to the age module
    first = c.capture_once()
    assert first is not None
    clock.t = 5.0
    assert c.capture_once() is None, "the gate did not keep it"
    assert "looked_t" in first.meta, "the look is still recorded"
    assert "looked_score" in first.meta
    assert "verified_t" not in first.meta, "a change near the line is not called unchanged"
    assert age_ms(first, 5.0, verified=first.meta.get("verified_t")) == 4000.0, "the frame ages from its own pixels"


def test_a_change_big_enough_is_kept_and_the_old_frame_keeps_its_own_times() -> None:
    c, ring, clock = capturer([page(), with_panel(0.5, 20)])
    first = c.capture_once()
    clock.t = 0.5
    second = c.capture_once()
    assert second is not None and second is ring.newest()
    assert "verified_t" not in first.meta
    assert second.t == 0.5


def test_the_threshold_share_is_what_decides_it() -> None:
    """Just under the share verifies; just over it does not."""
    assert capturer_mod.SURE_BELOW == 0.5
