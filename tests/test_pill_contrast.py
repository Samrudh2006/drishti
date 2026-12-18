"""What the surface draws, measured against whatever is behind it.

There is no panel body any more: the eye floats on the desktop and the card and the
caption carry their own ground. So contrast is measured the way a person meets it -
the colour composited over a white, a black and a mid-grey desktop - rather than
against one flat ink that no longer exists.
"""

from __future__ import annotations

from drishti.pill.palette import contrast, rgb
from drishti.pill.theme import PillTheme

AA_TEXT = 4.5
AA_GRAPHIC = 3.0
DESKTOPS = {"black": (0, 0, 0), "white": (255, 255, 255), "mid grey": (128, 128, 128)}


def _over(foreground: tuple[int, ...], background: tuple[int, int, int]) -> tuple[int, int, int]:
    alpha = foreground[3] / 255 if len(foreground) == 4 else 1.0
    return tuple(int(round(foreground[i] * alpha + background[i] * (1 - alpha))) for i in range(3))  # type: ignore[return-value]


def _luminance(value: tuple[int, int, int]) -> float:
    def channel(c: int) -> float:
        v = c / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in value)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(foreground: tuple[int, ...], background: tuple[int, int, int]) -> float:
    painted = _over(foreground, background)
    light, dark = sorted((_luminance(painted), _luminance(background)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def test_the_caption_is_readable_on_any_desktop() -> None:
    """The words under the eye sit on a scrim, over whatever the person has open."""
    theme = PillTheme()
    for name, desktop in DESKTOPS.items():
        measured = ratio(theme.text, _over(theme.caption_scrim, desktop))
        assert measured >= AA_TEXT, f"{name} desktop: the caption is {measured:.2f}:1, under {AA_TEXT}:1"


def test_the_card_and_its_rows_are_readable_on_any_desktop() -> None:
    theme = PillTheme()
    for name, desktop in DESKTOPS.items():
        ground = _over(theme.row_fill, desktop)
        for colour, floor, what in (
            (theme.text, AA_TEXT, "the task's name"),
            (theme.text_dim, AA_TEXT, "the quiet rows"),
            (theme.step_pending, AA_TEXT, "a step nobody has reached"),
            (theme.step_time_live, AA_GRAPHIC, "the running step's time"),
        ):
            measured = ratio(colour, ground)
            assert measured >= floor, f"{name} desktop: {what} is {measured:.2f}:1, under {floor}:1"


def test_the_eye_keeps_an_edge_on_any_desktop() -> None:
    """Cream inside a pine lid: one of the two always separates from the desktop."""
    theme = PillTheme()
    for name, desktop in DESKTOPS.items():
        best = max(
            ratio((251, 241, 222, 255), desktop),
            ratio((*rgb(theme.eye_lid_colour), 255), desktop),
        )
        assert best >= AA_GRAPHIC, f"{name} desktop: the eye's best edge is {best:.2f}:1, under {AA_GRAPHIC}:1"


def test_listening_and_waiting_are_two_different_ambers() -> None:
    """A ring that breathes is not a ring that has stopped: the hues have to differ."""
    theme = PillTheme()
    assert contrast(rgb("#E9A13B"), rgb(theme.eye_iris_colour)) > 1.6
    assert contrast(rgb(theme.eye_approval_colour), rgb(theme.eye_iris_colour)) > 1.3
    assert rgb("#E9A13B") != rgb(theme.eye_approval_colour)
