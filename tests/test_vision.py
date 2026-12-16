"""The camera: never automatic, visible while on, off when the task ends."""

from __future__ import annotations

from typing import Any

import pytest
from PIL import Image

from drishti.pill.model import PillModel
from drishti.vision import (
    Camera,
    CameraOff,
    CameraUnavailable,
    ScreenSource,
    TaskCamera,
    ask_for_camera,
    use_camera,
)


class FakeDevice:
    """A camera that hands back a synthetic frame and records what it was asked."""

    def __init__(self) -> None:
        self.opened = 0
        self.closed = 0
        self.grabs = 0

    def open(self, device: str = "") -> None:
        self.opened += 1

    def grab(self, max_edge: int) -> Image.Image:
        self.grabs += 1
        return Image.new("RGB", (320, 240), (10, 200, 30))

    def close(self) -> None:
        self.closed += 1


def test_the_camera_starts_off() -> None:
    camera = Camera(backend=FakeDevice())
    assert camera.is_on() is False
    assert camera.indicator() is False


def test_opening_requires_a_reason() -> None:
    camera = Camera(backend=FakeDevice())
    with pytest.raises(CameraUnavailable, match="stated reason"):
        camera.open(reason="  ")


def test_an_open_camera_reports_itself_on_the_indicator() -> None:
    camera = Camera(backend=FakeDevice())
    camera.open(reason="read a label")
    assert camera.is_on() is True
    assert camera.indicator() is True
    camera.close()
    assert camera.indicator() is False


def test_a_frame_while_off_is_an_error_not_a_blank_picture() -> None:
    camera = Camera(backend=FakeDevice())
    with pytest.raises(CameraOff):
        camera.grab()


def test_a_frame_while_on_is_the_device_frame() -> None:
    device = FakeDevice()
    camera = Camera(backend=device)
    camera.open(reason="read a receipt")
    frame = camera.grab()
    assert frame.size == (320, 240)
    assert device.grabs == 1
    assert camera.frames == 1


def test_closing_twice_closes_once() -> None:
    device = FakeDevice()
    camera = Camera(backend=device)
    camera.open(reason="x")
    camera.close()
    camera.close()
    assert device.closed == 1


def test_the_refusal_asks_once_and_does_not_open() -> None:
    device = FakeDevice()
    camera = Camera(backend=device)
    result = use_camera(camera, reason="read a label", language="tenglish")
    assert result.ok is False
    assert result.question == ask_for_camera("tenglish")
    assert device.opened == 0
    assert camera.is_on() is False
    assert camera.denied == 1


def test_a_yes_opens_it() -> None:
    device = FakeDevice()
    camera = Camera(backend=device)
    result = use_camera(camera, reason="read a label", approved=True)
    assert result.ok is True and result.opened_here is True
    assert device.opened == 1
    assert camera.is_on() is True


def test_the_question_is_in_the_users_language() -> None:
    assert "Camera" in ask_for_camera("tenglish")
    assert "కెమెరా" in ask_for_camera("te")
    assert "कैमरा" in ask_for_camera("hi")
    assert ask_for_camera("nonsense") == ask_for_camera("en")


def test_a_task_that_opened_the_camera_closes_it_when_it_ends() -> None:
    device = FakeDevice()
    camera = Camera(backend=device)
    camera.open(reason="read a label")
    with TaskCamera(camera):
        assert camera.is_on()
    assert camera.is_on() is False
    assert device.closed == 1


def test_a_task_that_did_not_open_it_leaves_it_alone() -> None:
    device = FakeDevice()
    camera = Camera(backend=device)
    with TaskCamera(camera):
        pass
    assert device.closed == 0


def test_a_task_closes_it_even_when_it_raises() -> None:
    device = FakeDevice()
    camera = Camera(backend=device)
    camera.open(reason="read a label")
    with pytest.raises(RuntimeError):
        with TaskCamera(camera):
            raise RuntimeError("the model fell over")
    assert camera.is_on() is False


def test_the_pill_shows_the_camera_only_while_it_is_on() -> None:
    from drishti.pill.draw import render

    off = render(PillModel())
    on = render(PillModel().set_camera(True))
    assert off.tobytes() != on.tobytes()
    assert PillModel().camera is False


def test_a_screen_frame_and_a_camera_frame_are_the_same_shape_to_the_model() -> None:
    """One frame source interface, so the prompt has no special case for either."""
    class Backend:
        def grab(self, display: Any, max_edge: int) -> Image.Image:
            return Image.new("RGB", (200, 100), (1, 2, 3))

    class Display:
        x = y = 0.0
        width_pt = 1920.0
        height_pt = 1080.0

    screen = ScreenSource(backend=Backend(), display=Display())
    camera = Camera(backend=FakeDevice())
    camera.open(reason="look")
    for source in (screen, camera):
        frame = source.grab()
        assert isinstance(frame, Image.Image)
        assert source.kind in ("screen", "camera")
        assert source.describe()
