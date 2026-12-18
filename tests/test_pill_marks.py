"""A step row's mark: a plain dot, and never a second copy of the eye.

The rows used to paste his eye, four times down a list, under a header that was the
same eye. That is decoration, and it dilutes the one mark that means something, so
a row is a dot now: a hairline for a step nobody has reached, a filled dot with a
ring for the step that is running, a tick for one that finished, and his kumkum for
one that failed. These tests hold that vocabulary down, and hold the eye out of it.
"""

from __future__ import annotations

from PIL import Image, ImageDraw

from drishti.pill import draw
from drishti.pill.mark import STEP_MARKS, MarkState, step_mark
from drishti.pill.model import PillModel
from drishti.pill.theme import PillTheme

THEME = PillTheme()
STATES = ("pending", "running", "done", "failed")


def _marker(state: str, scale: float = 1.0) -> Image.Image:
    w, h = THEME.px_row_mark() * 2, THEME.px_row_mark_h() * 2
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw._draw_row_marker(ImageDraw.Draw(layer), state, w / 2, h / 2, scale, THEME)
    return layer


def test_every_row_state_draws_a_mark_and_no_two_are_the_same() -> None:
    pictures = {state: _marker(state).tobytes() for state in STATES}
    assert len(set(pictures.values())) == len(STATES), "two row states draw the same mark"


def test_the_eye_is_not_a_row_bullet() -> None:
    """The marker is a dot: round, small, and nothing like the surface's eye."""
    for state in STATES:
        image = _marker(state)
        box = image.getchannel("A").getbbox()
        assert box is not None, state
        width, height = box[2] - box[0], box[3] - box[1]
        assert width <= 18 and height <= 18, f"the {state} mark is {width}x{height}, which is not a dot"


def test_a_step_that_has_not_run_is_the_quietest_mark() -> None:
    pending = _marker("pending")
    done = _marker("done")
    assert max(value for value in pending.getchannel("A").tobytes()) < 255
    assert max(value for value in done.getchannel("A").tobytes()) >= 200


def test_the_marks_are_his_palette_and_not_a_colour_of_ours() -> None:
    from drishti.pill import palette

    allowed = palette.palette_rgbs()
    for state in ("running", "failed"):
        image = _marker(state)
        raw = image.tobytes()
        used = {(raw[i], raw[i + 1], raw[i + 2]) for i in range(0, len(raw), 4) if raw[i + 3] > 200}
        assert used <= allowed, f"the {state} mark draws {used - allowed}"


def test_the_mark_a_row_wears_is_the_one_its_state_names() -> None:
    assert set(STEP_MARKS) == set(STATES)
    for state in STATES:
        assert step_mark(state) == STEP_MARKS[state]
    assert step_mark("nonsense") is None


def test_a_row_mark_never_moves() -> None:
    """A row is a still picture: the eye is the only thing on the surface that moves."""
    assert _marker("running").tobytes() == _marker("running").tobytes()


def test_render_mark_still_shows_his_seven_drawings_for_the_preview() -> None:
    for phase in ("hold", "listen", "confirm", "say", "plan", "stopped", "error"):
        image = draw.render_mark(MarkState(phase=phase), THEME, size=96)
        assert image.getbbox() is not None, phase
