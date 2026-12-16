"""The pointer lane's own rules, without a server or a screen.

check_url, is_loopback, cleartext_remote and lit_bbox decide whether a frame may
leave the machine and whether a URL may carry a key. They are pure, so they are
tested directly: the websocket client above them is exercised elsewhere.
"""

from __future__ import annotations

import pytest
from PIL import Image

from drishti.engine.point import dexter


@pytest.mark.parametrize("url", ["ws://127.0.0.1:8765/ws", "wss://pointer.example.com/ws"])
def test_a_url_that_names_a_websocket_path_is_accepted(url: str) -> None:
    assert dexter.check_url(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8765/ws",  # not a websocket scheme
        "ws://127.0.0.1:8765",  # no /ws path
        "ws://127.0.0.1:8765/ws?key=abc",  # a query could carry a key
        "ws:///ws",  # no host
    ],
)
def test_a_url_that_is_not_a_server_url_is_refused(url: str) -> None:
    with pytest.raises(dexter.PointerError):
        dexter.check_url(url)


def test_a_url_carrying_a_key_is_refused_without_echoing_it() -> None:
    with pytest.raises(dexter.PointerError) as refused:
        dexter.check_url("ws://user:secret@127.0.0.1:8765/ws")
    assert "secret" not in str(refused.value)


@pytest.mark.parametrize(
    ("host", "expected"),
    [(None, False), ("", False), ("localhost", True), ("LOCALHOST", True), ("127.0.0.1", True), ("::1", True), ("10.0.0.5", False), ("pointer.example.com", False)],
)
def test_loopback_is_recognised_by_address_not_by_name(host: str | None, expected: bool) -> None:
    assert dexter.is_loopback(host) is expected


def test_cleartext_to_another_machine_is_flagged_and_loopback_is_not() -> None:
    assert dexter.cleartext_remote("ws://127.0.0.1:8765/ws") is False
    assert dexter.cleartext_remote("ws://pointer.example.com/ws") is True
    assert dexter.cleartext_remote("wss://pointer.example.com/ws") is False


def test_a_blank_frame_has_no_lit_box_and_a_dot_does() -> None:
    assert dexter.lit_bbox(Image.new("RGB", (40, 30), (0, 0, 0))) is None
    img = Image.new("RGB", (40, 30), (0, 0, 0))
    img.putpixel((10, 12), (255, 255, 255))
    assert dexter.lit_bbox(img) == (10, 12, 11, 13)


def test_the_first_frame_is_due_and_a_request_waits_for_the_stride() -> None:
    steps = dexter._Steps(stride=4)
    assert steps.due(0) is True
    steps.requested(0)
    assert steps.due(3) is False  # awaiting an answer
    steps.awaiting = False
    assert steps.due(3) is False  # not a full stride yet
    assert steps.due(4) is True
