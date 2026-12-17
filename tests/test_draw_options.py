"""The options on a draw line, and the two things a drawing must survive.

`parse` is already covered line by line; this is the part that decides what a
drawing is allowed to say - its colour, its width, its pace, the name it can be
erased by - and the two later steps that turn a grid drawing into frame pixels
(`to_frame`) and hold it to the rate limit (`check`).
"""

from __future__ import annotations


import drishti.draw as draw
from drishti.engine.commands import Command, Rejected

W, H = 1280, 800


def parse(verb: str, rest: str, *, index: int = 0) -> object:
    raw = f"{verb} {rest}".strip()
    return draw.parse(
        verb,
        verb,
        rest,
        raw,
        index,
        lambda x, y: 0 <= x < W and 0 <= y < H,
        (W, H),
        None,
        Command,
    )


def ok(verb: str, rest: str) -> Command:
    got = parse(verb, rest)
    assert isinstance(got, Command), got
    return got


def refused(verb: str, rest: str) -> str:
    got = parse(verb, rest)
    assert isinstance(got, Rejected), got
    return got.reason


# ------------------------------------------------------------------- the names


def test_a_drawing_can_be_named_with_an_at_sign_or_an_id() -> None:
    assert ok("circle", "10 10 5 @badge").args["id"] == "badge"
    assert ok("circle", "10 10 5 id=badge").args["id"] == "badge"


def test_a_name_that_is_not_a_name_is_refused() -> None:
    assert "bad id" in refused("circle", "10 10 5 @not!valid")


def test_an_unknown_option_is_refused_rather_than_ignored() -> None:
    """An option nobody understands is a model guessing at a feature. Dropping
    it silently would draw something other than what was asked for."""
    assert "unknown circle option" in refused("circle", "10 10 5 glitter=yes")


# ------------------------------------------------------------------- the colour


def test_a_colour_can_be_named_hexed_or_given_bare() -> None:
    assert ok("circle", "10 10 5 color=red").args["color"] == "red"
    assert ok("circle", "10 10 5 colour=#ff0000").args["color"] == "#ff0000"
    assert ok("circle", "10 10 5 blue").args["color"] == "blue"


def test_a_colour_that_cannot_be_seen_is_refused() -> None:
    """Alpha below 0x40 is a drawing the person would not see and could not
    find again."""
    assert "nearly invisible" in refused("circle", "10 10 5 color=#00000010")


def test_a_colour_nobody_has_heard_of_is_refused_with_the_list() -> None:
    assert "unknown color" in refused("circle", "10 10 5 color=chartreuse-ish")


# -------------------------------------------------------------------- the marks


def test_an_icon_is_allowed_but_never_the_systems_own_mark() -> None:
    assert ok("label", '10 10 "here" icon=star.fill').args["icon"] == "star.fill"
    assert "not allowed" in refused("label", '10 10 "here" icon=apple.logo')


def test_a_width_has_a_range_and_a_speed_has_presets() -> None:
    assert ok("circle", "10 10 5 width=3").args["width"] == 3
    assert "width must be" in refused("circle", "10 10 5 width=99")
    assert ok("stroke", "10 10 20 20 speed=slow").args["speed"] == 300
    assert "speed must be" in refused("stroke", "10 10 20 20 speed=99999")


def test_keep_and_straight_are_flags_that_take_no_value() -> None:
    assert ok("circle", "10 10 5 keep").args["keep"] is True
    assert ok("arrow", "10 10 20 20 straight").args["straight"] is True


# ------------------------------------------------------------- text a drawing says


def test_text_with_a_control_character_is_refused() -> None:
    """A NUL in a drawing's words is not something to print and hope for."""
    assert "printable" in refused("text", '10 10 "a' + chr(0) + 'b"')


def test_text_that_asks_for_a_password_is_never_drawn() -> None:
    """A drawing that says 'enter your password' is how a person is trained to
    type one into the wrong window."""
    assert "password" in refused("label", '10 10 "enter your password"')


# ------------------------------------------------------------- grid to frame pixels


def test_a_grid_drawing_lands_in_frame_pixels() -> None:
    cmd = ok("circle", "500 500 100")
    placed = draw.to_frame(cmd, W, H)
    assert isinstance(placed, Command)
    assert placed.args["x"] == 640 and placed.args["y"] == 400


def test_a_box_keeps_its_place_and_its_size_in_pixels() -> None:
    """A box is placed like a click and sized like an inspect: the corner is a
    point on the grid, the width and height are lengths."""
    placed = draw.to_frame(ok("box", "500 500 250 250"), W, H)
    assert isinstance(placed, Command)
    assert (placed.args["x"], placed.args["y"]) == (640, 400)
    assert placed.args["w"] == 320 and placed.args["h"] == 200
