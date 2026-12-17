"""The one conversion between the frame the model sees and the screen it clicks."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from drishti.engine.adapter import OurBrain, _command_for
from drishti.engine.decide import parse
from drishti.engine.framespace import to_screen
from drishti.engine.gate import Frame


def display(width: int, height: int) -> Any:
    return SimpleNamespace(width_pt=width, height_pt=height, scale=1, x=0, y=0, display_id=1)


def frame(width: int, height: int, disp: Any = None) -> Frame:
    return Frame(width=width, height=height, display=disp, t=0.0)


def test_the_measured_numbers() -> None:
    """Every case the parent asked for, with the arithmetic it asked for."""
    # 1920x1080 captured at the 1280 cap.
    assert to_screen(640, 360, frame(1280, 720), display(1920, 1080)) == (960, 540)
    # 2560x1440 at the same cap.
    assert to_screen(640, 360, frame(1280, 720), display(2560, 1440)) == (1280, 720)
    # 1366x768: the ratio is not an integer, so this is where rounding shows.
    assert to_screen(640, 360, frame(1280, 720), display(1366, 768)) == (683, 384)
    # No downscale: unchanged, which is why a 640x360 fixture never saw the bug.
    assert to_screen(640, 360, frame(640, 360), display(640, 360)) == (640, 360)


def test_a_point_is_clamped_inside_the_display() -> None:
    """Rounding can push the last pixel off the screen; it is pulled back on."""
    for point in ((1279, 719), (2000, 900), (-5, -5)):
        x, y = to_screen(point[0], point[1], frame(1280, 720), display(1920, 1080))
        assert 0 <= x <= 1919 and 0 <= y <= 1079, (point, x, y)
    assert to_screen(2000, 900, frame(1280, 720), display(1920, 1080)) == (1919, 1079)


def test_no_display_means_no_conversion() -> None:
    """A frame that cannot say which display it came from is left as it was."""
    assert to_screen(640, 360, frame(1280, 720), None) == (640, 360)


def test_a_click_line_is_converted_at_the_one_choke_point() -> None:
    """click 640 360 on a downscaled frame reaches the client as 960 540."""
    parsed = parse("click 640 360")
    assert hasattr(parsed, "x"), parsed
    command = _command_for(parsed, "click", frame(1280, 720, display(1920, 1080)))
    assert (command.args["x"], command.args["y"]) == (960, 540), command.args


def test_a_drag_converts_both_ends() -> None:
    parsed = parse("drag 0 0 640 360")
    assert hasattr(parsed, "x2"), parsed
    command = _command_for(parsed, "drag", frame(1280, 720, display(1920, 1080)))
    assert (command.args["x1"], command.args["y1"]) == (0, 0), command.args
    assert (command.args["x2"], command.args["y2"]) == (960, 540), command.args


class _Ring:
    def __init__(self, one: Frame) -> None:
        self.one = one

    def newest(self) -> Frame:
        return self.one

    def latest(self, count: int = 1) -> list[Frame]:
        return [self.one]


class _Executor:
    """Records the command it was handed, the way the client would receive it."""

    def __init__(self) -> None:
        self.commands: list[Any] = []

    async def execute(self, command: Any, frame: Any) -> Any:
        self.commands.append(command)
        return SimpleNamespace(error=None)


def _brain(one: Frame) -> tuple[OurBrain, _Executor]:
    executor = _Executor()
    brain = OurBrain(provider=None, decider=None, ring=_Ring(one), executor=executor, gate=None, clock=None)
    return brain, executor


def test_the_engine_hands_the_client_screen_pixels() -> None:
    """The whole path: a parsed line, the adapter, the command the client gets."""
    one = frame(1280, 720, display(1920, 1080))
    brain, executor = _brain(one)
    parsed = parse("click 640 360")
    assert hasattr(parsed, "x"), parsed
    outcome = brain._execute(parsed)
    assert outcome.ok, outcome
    assert executor.commands, "nothing was posted"
    sent = executor.commands[-1]
    assert (sent.args["x"], sent.args["y"]) == (960, 540), sent.args


def test_an_element_line_keeps_the_client_own_numbers() -> None:
    """An element's centre is screen space already: it is built without the conversion."""
    from drishti.engine.adapter import _element_command

    parsed = parse("press #7", elements={7: {"role": "AXButton", "title": "Save", "x": 1500, "y": 900}})
    assert hasattr(parsed, "element"), parsed
    payload = {"role": "AXButton", "title": "Save", "x": 1500, "y": 900, "w": 40, "h": 20}
    command = _element_command(parsed, payload)
    assert command.args["element"] is payload
    assert (command.args["element"]["x"], command.args["element"]["y"]) == (1500, 900)


def test_an_overlay_box_is_converted_like_every_other_model_point() -> None:
    """Ink is written in frame space too, and the overlay paints in screen space."""
    from drishti.engine.adapter import _ink_command

    parsed = parse("ink circle 640 360 40")
    assert hasattr(parsed, "x"), parsed
    command = _ink_command(parsed, "circle", frame(1280, 720, display(1920, 1080)))
    assert (command.args["x"], command.args["y"]) == (960, 540), command.args
    # The radius takes the smaller scale so a circle cannot bulge on one axis.
    assert command.args["r"] == round(parsed.count * 1.5), command.args


def test_an_overlay_box_scales_its_size_but_does_not_clamp_it() -> None:
    from drishti.engine.adapter import _ink_command

    parsed = parse("ink box 0 0 1280 720")
    assert hasattr(parsed, "x2"), parsed
    command = _ink_command(parsed, "box", frame(1280, 720, display(1920, 1080)))
    assert (command.args["x"], command.args["y"]) == (0, 0), command.args
    assert (command.args["w"], command.args["h"]) == (1920, 1080), command.args


def test_an_arrow_converts_both_ends() -> None:
    from drishti.engine.adapter import _ink_command

    parsed = parse("ink arrow 0 0 640 360")
    assert hasattr(parsed, "x2"), parsed
    command = _ink_command(parsed, "arrow", frame(1280, 720, display(1920, 1080)))
    assert (command.args["x2"], command.args["y2"]) == (960, 540), command.args


def test_the_direct_command_lane_converts_too() -> None:
    """dispatch.py parses model lines outside the adapter, so it converts the same way."""
    from drishti.engine.commands import parse_line
    from drishti.engine.framespace import scaled_command

    command = parse_line("click 640 360", width=1280, height=720)
    scaled = scaled_command(command, frame(1280, 720), display(1920, 1080))
    assert (scaled.args["x"], scaled.args["y"]) == (960, 540), scaled.args

    drag = parse_line("drag 0 0 640 360", width=1280, height=720)
    scaled_drag = scaled_command(drag, frame(1280, 720), display(1920, 1080))
    assert (scaled_drag.args["x2"], scaled_drag.args["y2"]) == (960, 540), scaled_drag.args

    typed = parse_line('type "hello"', width=1280, height=720)
    assert scaled_command(typed, frame(1280, 720), display(1920, 1080)) is typed


def test_a_lane_with_no_display_leaves_the_numbers_alone() -> None:
    from drishti.engine.commands import parse_line
    from drishti.engine.framespace import scaled_command

    command = parse_line("click 640 360", width=1280, height=720)
    scaled = scaled_command(command, frame(1280, 720), None)
    assert (scaled.args["x"], scaled.args["y"]) == (640, 360), scaled.args
