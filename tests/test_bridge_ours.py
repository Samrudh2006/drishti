"""Parity: our bridge arithmetic against the vendored one, case by case.

Each case runs both implementations on the same command and frames and compares
the answers. The frames are real images, because the staleness rule and the
crop both read pixels: a fake frame would pass a test that proves nothing.
"""

from __future__ import annotations

from io import BytesIO
from typing import Any

import pytest
from PIL import Image

from drishti.engine import bridge as ours
from drishti.engine.commands import Command, parse_line
from vendored.server import dispatch as vendored_dispatch
from drishti.engine.types import Frame

VENDORED = vendored_dispatch


def image(width: int = 200, height: int = 120, *, colour: tuple[int, int, int] = (10, 10, 10)) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (width, height), colour).save(buffer, "PNG")
    return buffer.getvalue()


def frame(
    *, t: float = 0.0, display: int = 0, jpeg: bytes | None = None, width: int = 200, height: int = 120, **meta: Any
) -> Frame:
    return Frame(jpeg=jpeg or image(width, height), width=width, height=height, t=t, meta={"display": display, **meta})


def element_cmd(verb: str = "el_press") -> Command:
    return Command(verb=verb, args={"element": {"x": 40, "y": 20, "w": 60, "h": 30}}, raw=f"{verb} 1 7")


COORD_LINES = ["click 100 60", "drag 10 10 150 90", "point 5 5", "arrow 1 1 9 9", "copy 20 20 80 40", "say hello"]


@pytest.mark.parametrize("line", COORD_LINES)
def test_the_aim_point_matches(line: str) -> None:
    cmd = parse_line(line)
    assert cmd is not None
    assert ours.aim_point(cmd, frame()) == VENDORED.target(cmd, frame())


def test_the_aim_point_of_an_element_matches() -> None:
    cmd = element_cmd()
    assert ours.aim_point(cmd, frame(display=2)) == VENDORED.target(cmd, frame(display=2))
    assert ours.aim_point(cmd, frame(display=2)) == {"x": 70, "y": 35, "display": 2}


@pytest.mark.parametrize(
    "args",
    [
        {"x": 20, "y": 20, "w": 80, "h": 40},
        {"x": 0, "y": 0, "w": 200, "h": 120},
        {"x": -30, "y": -30, "w": 60, "h": 60},
        {"x": 190, "y": 110, "w": 40, "h": 40},
        {"x": 20, "y": 20, "w": 1, "h": 40},
        {"x": 500, "y": 500, "w": 10, "h": 10},
    ],
)
def test_the_copied_region_matches(args: dict[str, int]) -> None:
    got = ours.crop_png(frame(), args)
    want = VENDORED.crop_png(frame(), args)
    if want is None:
        assert got is None
    else:
        assert got is not None
        assert (got["width"], got["height"]) == (want["width"], want["height"])
        assert got["png"] == want["png"]


def test_a_crop_of_something_that_is_not_an_image_is_none() -> None:
    broken = frame(jpeg=b"not an image")
    assert ours.crop_png(broken, {"x": 0, "y": 0, "w": 50, "h": 50}) is None
    assert VENDORED.crop_png(broken, {"x": 0, "y": 0, "w": 50, "h": 50}) is None


def test_staleness_matches() -> None:
    cmd = parse_line("click 100 60")
    assert cmd is not None
    same = frame(t=0.0)
    older = frame(t=0.0)
    moved = frame(t=0.0, jpeg=image(200, 120, colour=(200, 30, 30)))
    resized = frame(t=0.0, width=400, height=240, jpeg=image(400, 240))
    cases = [
        (cmd, same, same, 0.0),  # the frame is the newest
        (cmd, older, frame(t=0.1), 1.0),  # inside the window
        (cmd, older, frame(t=0.1), 9.0),  # outside it, same pixels
        (cmd, moved, frame(t=0.1, jpeg=image(200, 120, colour=(0, 0, 0))), 9.0),  # the point changed
        (cmd, older, resized, 9.0),  # the display changed size
    ]
    for command, wrote_against, latest, now in cases:
        assert ours.is_stale(command, wrote_against, latest, now) == VENDORED.stale(command, wrote_against, latest, now)


def test_a_change_far_from_the_point_is_not_stale() -> None:
    """A ticking clock in the corner must not invalidate a click on a button."""
    before = frame(t=0.0)
    after_image = Image.new("RGB", (200, 120), (10, 10, 10))
    after_image.paste((250, 250, 250), (0, 0, 10, 10))  # top-left corner, far from 100,60
    buffer = BytesIO()
    after_image.save(buffer, "PNG")
    after = frame(t=0.1, jpeg=buffer.getvalue())
    cmd = parse_line("click 100 60")
    assert cmd is not None
    assert ours.is_stale(cmd, before, after, 9.0) is False
    assert VENDORED.stale(cmd, before, after, 9.0) is False


def test_an_element_command_is_never_stale() -> None:
    cmd = element_cmd()
    assert ours.is_stale(cmd, frame(), frame(t=0.1, jpeg=image(200, 120, colour=(9, 9, 9))), 99.0) is False


@pytest.mark.parametrize("cmd_id", ["c_000000000012", "c_1", "c_", "x_12", "c_12a", "c_" + "9" * 30, "", None, 12])
def test_the_command_serial_matches(cmd_id: Any) -> None:
    assert ours.serial(cmd_id) == VENDORED._cmd_serial(cmd_id)


@pytest.mark.parametrize(
    "error,mode",
    [
        ("no_target_app: nothing is focused", "background"),
        ("element_disabled: greyed out", "background"),
        ("off_target_element: not in this app", "dry-run"),
        ("no_target_app: nothing is focused", "drive"),
        ("a refusal nobody knows", "background"),
        ("", "background"),
        (None, "background"),
    ],
)
def test_the_recovery_hint_matches(error: Any, mode: str) -> None:
    assert ours.hint_for_refusal(error, mode) == VENDORED.recoverable(error, mode)


@pytest.mark.parametrize(
    "at,meta",
    [
        (100.0, {"client_ts": 99.5}),
        (0, {"client_ts": 0}),
        (5.0, {}),
        (None, {"client_ts": 1.0}),
        ("12", {"client_ts": 1.0}),
    ],
)
def test_the_session_clock_matches(at: Any, meta: dict[str, float]) -> None:
    made = frame(t=10.0, **meta)
    assert ours.session_time(at, made) == VENDORED.client_to_session(at, made)
    assert ours.session_time(at, None) == VENDORED.client_to_session(at, None)
