"""The camera is off unless it was asked for, and it says so while it is on.

A camera that opens by itself is a privacy failure, so the lifecycle is asserted
rather than assumed: no reason, no open; off means off; the pill's indicator is
exactly the device state.
"""

from __future__ import annotations

import pytest
from PIL import Image

from drishti.vision import Camera, CameraOff, CameraUnavailable


class FakeBackend:
    def __init__(self) -> None:
        self.opened: list[str] = []
        self.closed = 0
        self.grabs = 0

    def open(self, device: str) -> None:
        self.opened.append(device)

    def grab(self, max_edge: int) -> Image.Image:
        self.grabs += 1
        return Image.new("RGB", (4, 4), (1, 2, 3))

    def close(self) -> None:
        self.closed += 1


def test_the_camera_starts_off_and_the_indicator_says_so() -> None:
    camera = Camera(backend=FakeBackend())
    assert camera.is_on() is False
    assert camera.indicator() is False


def test_opening_without_a_stated_reason_is_refused() -> None:
    backend = FakeBackend()
    camera = Camera(backend=backend)
    with pytest.raises(CameraUnavailable) as caught:
        camera.open(reason="   ")
    assert "stated reason" in str(caught.value)
    assert backend.opened == []
    assert camera.is_on() is False


def test_a_grab_while_off_is_an_error_and_not_a_frame() -> None:
    camera = Camera(backend=FakeBackend())
    with pytest.raises(CameraOff):
        camera.grab()


def test_opening_opens_the_device_once_and_grabbing_counts_frames() -> None:
    backend = FakeBackend()
    camera = Camera(backend=backend, device="/dev/video0")
    camera.open(reason="read the label on this box")
    camera.open(reason="again")
    assert backend.opened == ["/dev/video0"]
    assert camera.is_on() and camera.indicator() is True
    camera.grab()
    camera.grab()
    assert camera.frames == 2
    assert "read the label on this box" in camera.describe()


def test_closing_twice_is_safe_and_puts_the_device_back() -> None:
    backend = FakeBackend()
    camera = Camera(backend=backend)
    camera.open(reason="read the label")
    camera.close()
    camera.close()
    assert backend.closed == 1
    assert camera.is_on() is False
    assert camera.indicator() is False
    assert camera.reason == ""
