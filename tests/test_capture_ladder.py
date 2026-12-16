"""The capture ladder's decisions, tested without a Windows screen.

The ladder is the part that has to be right: a capture call that returns black
must never reach the brain as a picture of the screen.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest
from PIL import Image

from drishti.capture import ladder as L
from drishti.capture.ladder import CaptureLadder, CaptureUnavailable, frame_stats, is_dead_frame


@dataclass
class Display:
    x: float = 0.0
    y: float = 0.0
    width_pt: float = 1920.0
    height_pt: float = 1080.0


class FakeRung:
    def __init__(self, name: str, behaviour: str = "ok", size: tuple[int, int] = (100, 80)) -> None:
        self.name = name
        self.behaviour = behaviour
        self.size = size
        self.calls = 0

    def available(self) -> bool:
        return self.behaviour != "unavailable"

    def grab(self, display: Any, max_edge: int) -> Image.Image:
        self.calls += 1
        if self.behaviour == "raise":
            raise RuntimeError("device lost")
        if self.behaviour == "black":
            return Image.new("RGB", self.size, (0, 0, 0))
        return Image.new("RGB", self.size, (220, 210, 200))


def test_first_rung_that_works_is_the_one_used() -> None:
    top, bottom = FakeRung("top"), FakeRung("bottom")
    ladder = CaptureLadder([top, bottom])
    ladder.grab(Display(), 1280)
    assert ladder.current == "top"
    assert (top.calls, bottom.calls) == (1, 0)


def test_a_raising_rung_demotes_and_stays_down() -> None:
    top, bottom = FakeRung("top", "raise"), FakeRung("bottom")
    ladder = CaptureLadder([top, bottom])
    first = ladder.grab(Display(), 1280)
    assert first.width == 100
    assert ladder.current == "bottom"
    ladder.grab(Display(), 1280)
    assert (top.calls, bottom.calls) == (1, 2)


def test_a_black_frame_demotes_even_though_the_call_succeeded() -> None:
    top, bottom = FakeRung("top", "black"), FakeRung("bottom")
    ladder = CaptureLadder([top, bottom])
    img = ladder.grab(Display(), 1280)
    assert img.getpixel((0, 0)) == (220, 210, 200)
    assert ladder.current == "bottom"
    assert ladder.describe()["rungs"][0]["dead"] == 1  # type: ignore[index]


def test_unavailable_rungs_are_skipped_without_an_attempt() -> None:
    off, on = FakeRung("off", "unavailable"), FakeRung("on")
    ladder = CaptureLadder([off, on])
    ladder.grab(Display(), 1280)
    assert off.calls == 0
    assert ladder.current == "on"


def test_every_rung_failing_raises_with_each_reason() -> None:
    ladder = CaptureLadder([FakeRung("a", "raise"), FakeRung("b", "black"), FakeRung("c", "unavailable")])
    with pytest.raises(CaptureUnavailable) as err:
        ladder.grab(Display(), 1280)
    text = str(err.value)
    assert "a: RuntimeError: device lost" in text
    assert "b: dead frame" in text
    assert "c: unavailable" in text


def test_the_better_rung_is_retried_after_the_reprobe_window() -> None:
    top, bottom = FakeRung("top", "raise"), FakeRung("bottom")
    ladder = CaptureLadder([top, bottom], reprobe_after=2)
    ladder.grab(Display(), 1280)  # top fails, drops to bottom
    ladder.grab(Display(), 1280)
    assert top.calls == 1
    top.behaviour = "ok"
    ladder.grab(Display(), 1280)  # window reached: top is tried again
    assert top.calls == 2
    assert ladder.current == "top"
    # The first frame ever served is not a switch; moving between rungs is.
    assert ladder.switches == 1
    top.behaviour = "raise"
    ladder.grab(Display(), 1280)
    assert ladder.current == "bottom"
    assert ladder.switches == 2


def test_stats_count_each_outcome() -> None:
    ladder = CaptureLadder([FakeRung("a", "raise"), FakeRung("b", "ok")])
    ladder.grab(Display(), 1280)
    ladder.grab(Display(), 1280)
    described = ladder.describe()
    assert described["grabs"] == 2
    rungs = described["rungs"]
    assert isinstance(rungs, list)
    assert rungs[0]["errors"] == 1
    assert rungs[1]["successes"] == 2
    assert rungs[0]["last_error"] == "RuntimeError: device lost"


def test_frames_are_capped_to_max_edge_like_every_other_backend() -> None:
    ladder = CaptureLadder([FakeRung("big", "bright", size=(1920, 1080))])
    img = ladder.grab(Display(), 1280)
    assert max(img.size) == 1280
    assert img.width == 1280 and img.height == 720


def test_an_empty_ladder_is_a_programming_error() -> None:
    with pytest.raises(ValueError):
        CaptureLadder([])


def test_black_and_near_black_frames_are_dead() -> None:
    assert is_dead_frame(Image.new("RGB", (640, 480), (0, 0, 0)))
    assert is_dead_frame(Image.new("RGB", (640, 480), (2, 2, 3)))


def test_a_dark_ui_is_not_a_dead_frame() -> None:
    # A dark-mode window: low average, but the widgets are real pixels.
    img = Image.new("RGB", (640, 480), (18, 18, 20))
    for x in range(0, 640, 40):
        img.putpixel((x, 10), (200, 200, 200))
    stats = frame_stats(img)
    assert stats.mean_luma < 30
    assert not is_dead_frame(img)


def test_a_bright_frame_is_not_dead() -> None:
    assert not is_dead_frame(Image.new("RGB", (640, 480), (250, 250, 250)))


def test_frame_stats_measures_mean_and_black_fraction() -> None:
    img = Image.new("RGB", (100, 100), (0, 0, 0))
    for y in range(50):
        for x in range(100):
            img.putpixel((x, y), (255, 255, 255))
    stats = frame_stats(img)
    assert stats.black_fraction == pytest.approx(0.5, abs=0.02)
    assert stats.mean_luma == pytest.approx(127.5, abs=1.0)


def test_a_one_pixel_frame_is_dead() -> None:
    assert is_dead_frame(Image.new("RGB", (1, 1), (255, 255, 255)))


def test_ladder_constants_are_the_documented_ones() -> None:
    assert (L.BLACK_LEVEL, L.MIN_MEAN_LUMA, L.MAX_BLACK_FRACTION) == (8, 3.0, 0.995)
