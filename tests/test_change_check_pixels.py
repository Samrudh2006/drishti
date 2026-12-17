"""What the done check can tell when the client reports no changed region.

The shipped Windows client sends `changed_rect: null` (changed_rect.py:7), and the
region rule reads an unreported region as a possible change, so a check that only
had the region could never answer "nothing moved" - every done passed it. Both
frames' pictures are in the check's hands, so the answer comes from the pixels.
"""

from __future__ import annotations

from io import BytesIO

from PIL import Image, ImageDraw

from drishti.engine.adapter import _our_frame
from tests.test_change_baseline import Raw, Ring, brain_with


def picture(shade: int, *, box: bool = False) -> bytes:
    image = Image.new("RGB", (320, 240), (shade, shade, shade))
    if box:
        ImageDraw.Draw(image).rectangle([40, 40, 280, 200], fill=(10, 10, 10))
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    return buffer.getvalue()


def frames(*, same: bool) -> list[Raw]:
    """A task's own frame and one the client captured after it."""
    start = Raw(seq=1, changed=None)
    start.jpeg = picture(200)
    start.meta = {"windows": 1}
    later = Raw(seq=2, changed=None)
    later.jpeg = picture(200) if same else picture(200, box=True)
    later.meta = {"windows": 1}
    return [start, later]


def test_a_screen_that_did_not_change_is_not_a_change() -> None:
    """Same picture, no region reported: the done check has to be able to say so."""
    ring = Ring(frames(same=True))
    brain = brain_with(ring)
    start = _our_frame(ring.newest())
    assert start is not None
    check = brain._changed_since(start)()
    assert check.verdict is False, (
        "the screen is the same picture and the check still called it a change "
        f"(state={check.state!r}, detail={check.detail!r}); a client that reports no changed "
        "region can never fail a done"
    )
    assert check.state == "unchanged", check.state


def test_a_screen_that_changed_is_still_a_change() -> None:
    """The other half: a real change is still evidence, from the pixels."""
    ring = Ring(frames(same=False))
    brain = brain_with(ring)
    start = _our_frame(ring.newest())
    assert start is not None
    check = brain._changed_since(start)()
    assert check.verdict is True, (check.state, check.detail)
    assert check.state == "changed", check.state
