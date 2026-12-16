"""The shared value types, pinned before we replace them.

These are the shapes everything else passes around - a frame, a display, a message,
a tool - so their fields and the small behaviour on them (the base64 of a frame, the
data URL a provider is handed) are a contract, not an implementation detail. The
tests pin the contract: what a default is, what a frame's data URL looks like, and
that a display's geometry keeps its negative origin.
"""

from __future__ import annotations

import base64
import importlib
import os

TARGET = os.environ.get("DRISHTI_TYPES_MODULE", "drishti.engine.types")
types = importlib.import_module(TARGET)

JPEG = b"\xff\xd8\xff\xe0hello"


def test_a_frame_keeps_its_bytes_and_says_what_it_is() -> None:
    frame = types.Frame(jpeg=JPEG, width=640, height=360, t=12.5)
    assert frame.jpeg == JPEG
    assert (frame.width, frame.height, frame.t) == (640, 360, 12.5)
    assert frame.mime == "image/jpeg"
    assert frame.b64() == base64.b64encode(JPEG).decode("ascii")
    assert frame.data_url() == "data:image/jpeg;base64," + base64.b64encode(JPEG).decode("ascii")


def test_a_frames_defaults_are_the_ones_the_brain_relies_on() -> None:
    frame = types.Frame(jpeg=JPEG, width=1, height=1, t=0.0)
    assert frame.seq == 0
    assert frame.display is None
    assert frame.changed is True  # a frame with no change gate in front of it is kept
    assert frame.diff == 0.0
    assert frame.label == ""
    assert frame.meta == {}


def test_a_display_keeps_its_origin_including_a_negative_one() -> None:
    display = types.DisplayGeometry(2, -1280.0, 40.0, 1280.0, 720.0, 2.0)
    assert (display.display_id, display.x, display.y) == (2, -1280.0, 40.0)
    assert (display.width_pt, display.height_pt, display.scale) == (1280.0, 720.0, 2.0)
    assert display.is_main is True


def test_a_message_and_a_tool_are_the_shapes_the_adapters_expect() -> None:
    message = types.Message(role="user", content="hello")
    assert (message.role, message.content) == ("user", "hello")
    tool = types.ToolSpec(name="act", description="do a thing")
    assert (tool.name, tool.description, tool.parameters) == ("act", "do a thing", {})


def test_two_frames_with_the_same_fields_are_equal() -> None:
    """Dataclass equality is used to compare frames in tests and in the ring."""
    one = types.Frame(jpeg=JPEG, width=2, height=2, t=1.0)
    two = types.Frame(jpeg=JPEG, width=2, height=2, t=1.0)
    assert one == two
    assert one != types.Frame(jpeg=JPEG, width=2, height=2, t=2.0)
