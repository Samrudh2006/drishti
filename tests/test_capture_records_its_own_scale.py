"""The capture writes what it downscaled by, and the reader's fallback bites.

The fault this closes: `scale_for` falls back to `frame.meta["scale"]` when the
display record has not arrived, and nothing wrote that key. So on the Windows
runner a 960x540 capture of a 1920x1080 desktop read as 1:1, 16 of 35 elements
were dropped as "outside the frame", and the numbers were identical before and
after the fix that read the key. A fix whose reader has nothing to read is the
shape this file exists to prevent: the assertion here is not that the key exists,
it is that the elements come back.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from PIL import Image

from drishti.capture.capturer import Capturer
from drishti.client.ax import dropped, numbered
from drishti.clock import SessionClock
from drishti.engine.framespace import scale_for
from drishti.engine.types import DisplayGeometry


class Backend:
    """A grab that returns a picture of a fixed size, whatever the display is."""

    name = "fake"

    def __init__(self, width: int, height: int) -> None:
        self.width, self.height = width, height

    def grab(self, display: Any, max_edge: int) -> Image.Image:
        return Image.new("RGB", (self.width, self.height), (40, 40, 40))


def capture(display_w: float, display_h: float, frame_w: int, frame_h: int) -> Any:
    display = DisplayGeometry(display_id=0, x=0.0, y=0.0, width_pt=display_w, height_pt=display_h)
    capturer = Capturer(Backend(frame_w, frame_h), display, SessionClock())
    frame = capturer.capture_once()
    assert frame is not None, "the first frame is always kept"
    return frame


def element(x: int, y: int, w: int = 120, h: int = 24) -> SimpleNamespace:
    return SimpleNamespace(role="button", title="Save", x=x, y=y, w=w, h=h)


def test_a_downscaled_capture_records_the_factor_it_applied() -> None:
    frame = capture(1920.0, 1080.0, 960, 540)
    assert frame.meta["scale"] == 2.0, frame.meta
    assert scale_for(frame, None) == (2.0, 2.0)


def test_a_frame_at_full_size_records_one() -> None:
    frame = capture(1280.0, 800.0, 1280, 800)
    assert frame.meta["scale"] == 1.0
    assert scale_for(frame, None) == (1.0, 1.0)


def test_the_recorded_scale_is_what_keeps_the_elements_in_the_table() -> None:
    """The assertion that matters: 35 found, and the table carries them."""
    frame = capture(1920.0, 1080.0, 960, 540)
    # Controls spread over the whole screen, including the right and bottom edges
    # that a 1:1 reading of a 960x540 frame calls outside it.
    found = [element(40 + 60 * i, 20 + 20 * i) for i in range(20)]
    found += [element(1800, 1000), element(1700, 900), element(960, 520)]
    kept = numbered(found, frame=frame, display=None)
    assert len(kept) == len(found), f"{dropped(found, frame=frame, display=None)}: the scale did not bite"
    assert dropped(found, frame=frame, display=None)["outside the frame"] == 0

    # And without the key the reader has nothing, which is the bug: the same
    # elements are dropped, so this test fails if the writer stops writing.
    del frame.meta["scale"]
    assert dropped(found, frame=frame, display=None)["outside the frame"] > 0, (
        "without the key the drop comes back, which is what was fixed"
    )


def test_a_picture_that_is_not_this_display_says_nothing_rather_than_a_guess() -> None:
    """A crop is not a downscale: writing a factor for it would be a lie about
    what the frame's numbers mean, so the key is left out."""
    display = DisplayGeometry(display_id=0, x=0.0, y=0.0, width_pt=1920.0, height_pt=1080.0)
    # A 960x1080 slice: the right width, the wrong shape.
    capturer = Capturer(Backend(960, 1080), display, SessionClock())
    frame = capturer.capture_once()
    assert frame is not None
    assert "scale" not in frame.meta, frame.meta
    assert scale_for(frame, None) is None
