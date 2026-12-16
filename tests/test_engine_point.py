"""The pointer lane: gesture reading, the wire format, and what it refuses.

Dexter is the pointer model: it sends rows of mouse state and this side reads a
gesture out of them, turns the gesture into ordinary command lines, and speaks a
strict msgpack protocol to the server. Everything that decides what a click
becomes is pure, so it can be pinned before anything moves.

The package is named once, so pointing DRISHTI_POINT_PACKAGE at our copy runs
the same tests against the port.
"""

from __future__ import annotations

import importlib
import os
from typing import Any

import pytest

PKG = os.environ.get("DRISHTI_POINT_PACKAGE", "drishti.engine.point")


def part(name: str) -> Any:
    return importlib.import_module(f"{PKG}.{name}")


def gestures() -> Any:
    return part("gestures")


def wire() -> Any:
    return part("wire")


def dexter() -> Any:
    return part("dexter")


ROW = (0.5, 0.5, 0.0, 0.0, 0.0)


def rows(
    *, left: float = 0.0, right: float = 0.0, scroll: float = 0.0, n: int = 3, x: float = 0.5, y: float = 0.5
) -> list:
    return [(x, y, left, right, scroll) for _ in range(n)]


# ------------------------------------------------------------------ gestures


def test_a_step_with_no_button_is_a_move() -> None:
    g = gestures().classify(rows(), held=False)
    assert (g.kind, g.x, g.y, g.ticks) == ("move", 0.5, 0.5, 0)


def test_a_button_held_through_the_step_is_a_hold() -> None:
    assert gestures().classify(rows(left=1.0), held=False).kind == "hold"


def test_letting_go_of_a_hold_is_a_release() -> None:
    assert gestures().classify(rows(left=0.0), held=True).kind == "release"


def test_one_press_and_a_release_is_a_click() -> None:
    step = [ROW, (0.5, 0.5, 1.0, 0.0, 0.0), ROW]
    assert gestures().classify(step, held=False).kind == "click"


def test_two_presses_in_a_step_are_a_double_click() -> None:
    step = [ROW, (0.5, 0.5, 1.0, 0.0, 0.0), ROW, (0.5, 0.5, 1.0, 0.0, 0.0)]
    assert gestures().classify(step, held=False).kind == "double"


def test_a_right_button_press_is_a_right_click() -> None:
    assert gestures().classify(rows(right=1.0), held=False).kind == "right"


def test_a_scroll_step_carries_its_ticks_and_its_sign() -> None:
    up = gestures().classify(rows(scroll=2.0, n=1), held=False)
    down = gestures().classify(rows(scroll=-2.0, n=1), held=False)
    assert (up.kind, up.ticks) == ("scroll", 2)
    assert (down.kind, down.ticks) == ("scroll", -2)


def test_a_scroll_too_small_to_mean_anything_is_ignored() -> None:
    assert gestures().classify(rows(scroll=0.2, n=1), held=False).kind == "move"


def test_a_fractional_scroll_still_moves_at_least_one_line() -> None:
    assert gestures().classify(rows(scroll=-0.6, n=1), held=False).ticks == -1


def test_the_gesture_is_at_the_last_rows_position() -> None:
    step = [(0.1, 0.1, 0.0, 0.0, 0.0), (0.9, 0.8, 0.0, 0.0, 0.0)]
    g = gestures().classify(step, held=False)
    assert (g.x, g.y) == (0.9, 0.8)


def test_a_point_is_converted_to_pixels_and_kept_inside_the_capture() -> None:
    rect = wire().Rect(100, 50, 800, 600)
    to_px = gestures().to_px
    assert to_px(0.0, 0.0, rect) == (100, 50)
    assert to_px(1.0, 1.0, rect) == (899, 649)
    assert to_px(-5.0, 5.0, rect) == (100, 649)


def test_a_double_click_is_seen_in_the_whole_step() -> None:
    step = [ROW, (0.5, 0.5, 1.0, 0.0, 0.0), ROW, (0.5, 0.5, 1.0, 0.0, 0.0)]
    assert gestures().presses_twice(step) is True
    assert gestures().presses_twice([ROW, (0.5, 0.5, 1.0, 0.0, 0.0), ROW]) is False


# ----------------------------------------------------------------- the lane


def a_lane() -> Any:
    return gestures().Lane(wire().Rect(0, 0, 1000, 1000))


def test_a_move_becomes_a_move_line_once() -> None:
    lane = a_lane()
    g = gestures().Gesture("move", 0.25, 0.75)
    assert lane.lines(g) == ["move 250 750"]
    assert lane.lines(g) == [], "a move of the same point again is not worth a line"
    assert lane.cursor == (250, 750)


def test_a_tiny_move_is_not_worth_a_line() -> None:
    lane = a_lane()
    lane.cursor = (250, 750)
    assert lane.lines(gestures().Gesture("move", 0.251, 0.750)) == []


def test_a_click_double_and_right_click_become_their_lines() -> None:
    lane = a_lane()
    assert lane.lines(gestures().Gesture("click", 0.1, 0.2)) == ["click 100 200"]
    assert lane.lines(gestures().Gesture("double", 0.1, 0.2)) == ["double 100 200"]
    assert lane.lines(gestures().Gesture("right", 0.1, 0.2)) == ["click 100 200 right"]


def test_a_scroll_becomes_a_negative_scroll_line() -> None:
    lane = a_lane()
    assert lane.lines(gestures().Gesture("scroll", 0.5, 0.5, ticks=1)) == ["scroll 500 500 0 -40"]
    assert lane.lines(gestures().Gesture("scroll", 0.5, 0.5, ticks=-2)) == ["scroll 500 500 0 80"]


def test_a_hold_that_moves_becomes_one_drag_and_never_a_raw_press() -> None:
    lane = a_lane()
    assert lane.lines(gestures().Gesture("hold", 0.1, 0.1)) == []
    assert lane.held is True
    assert lane.lines(gestures().Gesture("release", 0.4, 0.4)) == ["drag 100 100 400 400"]
    assert lane.held is False


def test_a_hold_released_where_it_started_is_a_click() -> None:
    lane = a_lane()
    lane.lines(gestures().Gesture("hold", 0.1, 0.1))
    assert lane.lines(gestures().Gesture("release", 0.101, 0.100)) == ["click 100 100"]


def test_another_gesture_during_a_hold_drops_the_hold() -> None:
    lane = a_lane()
    lane.lines(gestures().Gesture("hold", 0.1, 0.1))
    assert lane.lines(gestures().Gesture("click", 0.5, 0.5)) == ["click 500 500"]
    assert lane.held is False, "nothing was pressed, so nothing is left down"


def test_every_line_the_lane_made_is_kept() -> None:
    lane = a_lane()
    lane.lines(gestures().Gesture("click", 0.1, 0.1))
    lane.lines(gestures().Gesture("move", 0.9, 0.9))
    assert lane.sent == ["click 100 100", "move 900 900"]


# ------------------------------------------------------------------ the wire


def test_a_rect_survives_the_wire() -> None:
    rect = wire().Rect(1, 2, 3, 4)
    assert rect.to_map() == {"x": 1, "y": 2, "w": 3, "h": 4}


def test_what_the_client_sends_is_msgpack_with_its_type() -> None:
    import msgpack

    assert msgpack.unpackb(wire().keepalive(), raw=False) == {"type": "keepalive"}
    assert msgpack.unpackb(wire().warmup(b"jpeg"), raw=False) == {"type": "warmup", "frame": b"jpeg"}


def test_the_config_message_names_the_protocol_and_this_operating_system() -> None:
    import msgpack

    data = msgpack.unpackb(wire().config("0.1.0"), raw=False)
    assert (data["type"], data["protocol_version"]) == ("config", 106)
    assert data["platform"] == wire().platform_name()
    assert data["features"] == []


@pytest.mark.parametrize(
    ("sys_platform", "name"),
    [("win32", "windows"), ("darwin", "macos"), ("linux", "linux"), ("linux2", "linux")],
)
def test_the_platform_is_the_machine_it_runs_on(sys_platform: str, name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """It said macos on every machine, which on a Windows product is a lie told
    to the server in the first message."""
    monkeypatch.setattr("sys.platform", sys_platform)
    assert wire().platform_name() == name


def test_nothing_the_client_sends_calls_this_upstream_name() -> None:
    import msgpack

    for message in (wire().config("0.1.0"), wire().keepalive(), wire().session("session_begin", "abc")):
        assert b"freefall" not in message.lower()
    assert msgpack.unpackb(wire().config("drishti"), raw=False)["package_version"] == "drishti"


def test_the_client_introduces_itself_as_drishti() -> None:
    assert dexter().DexterPointer("ws://127.0.0.1:8765/ws").package_version == "drishti"


@pytest.mark.parametrize("kind", ["session_begin", "session_end"])
def test_a_session_message_needs_a_sane_id(kind: str) -> None:
    import msgpack

    data = msgpack.unpackb(wire().session(kind, "abc-123"), raw=False)
    assert (data["type"], data["session_id"]) == (kind, "abc-123")
    with pytest.raises(ValueError):
        wire().session(kind, "../etc")
    with pytest.raises(ValueError):
        wire().session("other", "abc")


def test_an_instruction_cannot_be_blank() -> None:
    with pytest.raises(ValueError):
        wire().instruction("s", "   ", 1)


def test_an_observation_needs_five_state_values() -> None:
    wire().obs("s", b"j", (0.0, 0.0, 0.0, 0.0, 0.0), 1, 0.0, True)
    with pytest.raises(ValueError):
        wire().obs("s", b"j", (0.0, 0.0), 1, 0.0, True)


def a_server_config(**over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "type": "server_config",
        "protocol_version": 106,
        "control_hz": 30,
        "image_schedule": {
            "request_stride": 2,
            "images_per_request": 1,
            "image_stride": 1,
            "image_on_every_capture": False,
        },
        "play": {
            "button_threshold": 0.5,
            "cursor_deadzone": 0.01,
            "scroll_threshold": 0.5,
            "scroll_gain": 1.0,
        },
        "combine": {"name": "sum"},
        "model": "dexter-1",
    }
    data.update(over)
    return data


def packed(data: dict[str, Any]) -> bytes:
    import msgpack

    return msgpack.packb(data, use_bin_type=True)


def test_a_server_config_is_read_into_its_dataclass() -> None:
    kind, cfg = wire().decode(packed(a_server_config()))
    assert kind == "server_config"
    assert (cfg.control_hz, cfg.request_stride, cfg.combine, cfg.model) == (30, 2, "sum", "dexter-1")


def test_a_server_speaking_another_protocol_is_refused() -> None:
    with pytest.raises(wire().WireError) as caught:
        wire().decode(packed(a_server_config(protocol_version=105)))
    assert "server speaks protocol 105" in str(caught.value)


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ("not bytes", "expected a binary message"),
        (b"not msgpack at all", "not msgpack"),
        (packed({"no_type": 1}), "missing field 'type'"),
        (packed({"type": "surprise"}), "unexpected message 'surprise'"),
        (packed({"type": "view_refused", "reason": "no"}), None),
        (packed({"type": "actions", "rows": []}), "actions need 1 to 64 rows"),
        (packed({"type": "actions", "rows": [[0, 0, 0, 0]]}), "an action row needs 5 values"),
    ],
)
def test_a_malformed_message_is_refused_with_a_reason(data: Any, message: str | None) -> None:
    if message is None:
        assert wire().decode(data)[1] == "no"
        return
    with pytest.raises(wire().WireError) as caught:
        wire().decode(data)
    assert message in str(caught.value)


def a_actions(**over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "type": "actions",
        "session_id": "abc",
        "rows": [[0.1, 0.2, 1.0, 0.0, 0.0]],
        "first_frame_id": 5,
        "read_frame_id": 4,
        "inference_ms": 12.5,
    }
    data.update(over)
    return data


def test_an_actions_message_is_read_into_rows_of_five() -> None:
    kind, actions = wire().decode(packed(a_actions()))
    assert kind == "actions"
    assert actions.rows == ((0.1, 0.2, 1.0, 0.0, 0.0),)
    assert (actions.first_frame_id, actions.read_frame_id, actions.step_status) == (5, 4, None)


@pytest.mark.parametrize(
    ("over", "message"),
    [
        ({"step_status": ["nope"]}, "unknown step_status"),
        ({"step_status": "maybe"}, "unknown step_status"),
        ({"first_frame_id": 4}, "first_frame_id must be after read_frame_id"),
        ({"session_id": "a b"}, "bad session id"),
        ({"inference_ms": float("inf")}, "must be a finite number"),
        ({"read_frame_id": True}, "wrong type"),
    ],
)
def test_an_actions_message_that_cannot_be_trusted_is_refused(over: dict[str, Any], message: str) -> None:
    with pytest.raises(wire().WireError) as caught:
        wire().decode(packed(a_actions(**over)))
    assert message in str(caught.value)


def test_a_rect_that_is_not_a_rect_is_refused() -> None:
    with pytest.raises(wire().WireError) as caught:
        wire().decode(packed({"type": "view_set", "capture": {"x": 0, "y": 0, "w": 0, "h": 10}}))
    assert "rect needs a positive size" in str(caught.value)


# --------------------------------------------------------- dexter's own checks


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("ws://user:pw@127.0.0.1:8765/ws", "must not carry a user or password"),
        ("http://127.0.0.1:8765/ws", "must be ws:// or wss://host:port/ws"),
        ("ws://127.0.0.1:8765/other", "speaks on the /ws path only"),
        ("ws://127.0.0.1:8765/ws?key=secret", "speaks on the /ws path only"),
    ],
)
def test_a_dexter_url_that_would_leak_or_misfire_is_refused(url: str, message: str) -> None:
    with pytest.raises(dexter().PointerError) as caught:
        dexter().check_url(url)
    assert message in str(caught.value)
    assert "secret" not in str(caught.value), "the message must not echo a URL that may carry a key"


def test_a_plain_dexter_url_is_kept_as_it_is() -> None:
    assert dexter().check_url("ws://127.0.0.1:8765/ws") == "ws://127.0.0.1:8765/ws"
    assert dexter().check_url("wss://dexter.example.com/ws") == "wss://dexter.example.com/ws"


@pytest.mark.parametrize(
    ("host", "loopback"),
    [
        ("localhost", True),
        ("LOCALHOST", True),
        ("127.0.0.1", True),
        ("::1", True),
        ("10.0.0.1", False),
        ("example.com", False),
        (None, False),
        ("", False),
    ],
)
def test_which_hosts_are_this_machine(host: str | None, loopback: bool) -> None:
    assert dexter().is_loopback(host) is loopback


def test_cleartext_to_another_machine_is_flagged_and_to_this_one_is_not() -> None:
    assert dexter().cleartext_remote("ws://dexter.example.com/ws") is True
    assert dexter().cleartext_remote("ws://127.0.0.1:8765/ws") is False
    assert dexter().cleartext_remote("wss://dexter.example.com/ws") is False


def test_the_lit_region_of_a_frame_is_where_the_pointer_went() -> None:
    from PIL import Image

    img = Image.new("RGB", (100, 100), (0, 0, 0))
    assert dexter().lit_bbox(img) is None
    for x in range(10, 20):
        for y in range(30, 40):
            img.putpixel((x, y), (255, 255, 255))
    assert dexter().lit_bbox(img) == (10, 30, 20, 40)


def test_a_point_result_says_what_it_did_in_one_line() -> None:
    result = dexter().PointResult(
        status="done",
        detail="clicked",
        steps=3,
        step_ms=[10.0, 30.0, 20.0],
        inference_ms=[5.0, 7.0],
        setup_ms=120.0,
        first_press_ms=250.0,
    )
    assert result.summary() == (
        "pointer done (clicked), 3 steps, step median 20 ms, max 30 ms, "
        "inference median 7 ms, setup 120 ms, first press 250 ms"
    )


def test_a_point_result_with_nothing_to_report_still_says_something() -> None:
    assert dexter().PointResult(status="timeout").summary() == "pointer timeout, setup 0 ms"
