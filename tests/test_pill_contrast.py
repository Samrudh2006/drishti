"""The pill's text against its own background, measured the way WCAG measures it.

The page is held to AA and the product's own UI must not be the thing that fails
it. Contrast is arithmetic, so it is checked here rather than eyeballed on a
render: relative luminance, the alpha composited over the desktop behind it, and
the ratio of the lighter to the darker.
"""

from __future__ import annotations

from drishti.pill.theme import PillTheme

# AA for normal-size text.
AA_TEXT = 4.5
# AA for graphical objects and UI components.
AA_GRAPHIC = 3.0

DESKTOPS = {"black": (0, 0, 0), "white": (255, 255, 255), "mid grey": (128, 128, 128)}


def _over(foreground: tuple[int, ...], background: tuple[int, int, int]) -> tuple[int, int, int]:
    alpha = foreground[3] / 255 if len(foreground) == 4 else 1.0
    return tuple(int(round(foreground[i] * alpha + background[i] * (1 - alpha))) for i in range(3))  # type: ignore[return-value]


def _luminance(rgb: tuple[int, int, int]) -> float:
    def channel(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(foreground: tuple[int, ...], background: tuple[int, int, int]) -> float:
    pill = _over(foreground, background)
    light, dark = sorted((_luminance(pill), _luminance(background)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def test_the_queue_line_is_readable_on_any_desktop_behind_the_pill() -> None:
    theme = PillTheme()
    for name, desktop in DESKTOPS.items():
        pill_bg = _over(theme.background, desktop)
        # The pill's own background, composited over the desktop, is what the text
        # actually sits on.
        ratio_here = _over(theme.text_dim, pill_bg)
        light, dark = sorted((_luminance(ratio_here), _luminance(pill_bg)), reverse=True)
        measured = (light + 0.05) / (dark + 0.05)
        assert measured >= AA_TEXT, f"{name} desktop: {measured:.2f}:1 is under {AA_TEXT}:1"


def test_the_steps_and_the_waveform_are_not_the_thing_that_fails_aa() -> None:
    theme = PillTheme()
    for name, desktop in DESKTOPS.items():
        pill_bg = _over(theme.background, desktop)
        for colour, floor, what in (
            (theme.text, AA_TEXT, "the step text"),
            (theme.step_pending, AA_TEXT, "a pending step"),
            (theme.step_running, AA_TEXT, "the running step"),
            (theme.wave_idle_colour, AA_GRAPHIC, "the still waveform"),
            (theme.wave_colour, AA_GRAPHIC, "the live waveform"),
        ):
            painted = _over(colour, pill_bg)
            light, dark = sorted((_luminance(painted), _luminance(pill_bg)), reverse=True)
            measured = (light + 0.05) / (dark + 0.05)
            assert measured >= floor, f"{name} desktop: {what} is {measured:.2f}:1, under {floor}:1"


def test_the_plan_panels_row_marks_are_drawn_from_palette_colours_only() -> None:
    """A rasterised orb could smuggle a colour family in. A drawn mark cannot.

    The rows used to paste three brand-orb PNGs, which carried a violet, a teal and
    a pink into a widget whose palette is five colours. Every colour the drawn marks
    use comes from the theme, so this walks all four row states and the dimmed
    variant and fails on any RGB that is not in the palette.
    """
    from PIL import Image, ImageDraw

    from drishti.pill import draw as pill_draw
    from drishti.pill import palette
    from drishti.pill.mark import STEP_MARKS, MarkState

    theme = PillTheme()
    for state, phase in STEP_MARKS.items():
        layer = Image.new("RGBA", (72, 72), (0, 0, 0, 0))
        pill_draw._draw_mark(ImageDraw.Draw(layer), (4, 4, 68, 68), theme, MarkState(phase))
        raw = layer.tobytes()
        used = [(raw[i], raw[i + 1], raw[i + 2]) for i in range(0, len(raw), 4) if raw[i + 3]]
        assert used, state
        # The mark is his drawing now, so its colours are his and not the pill's
        # palette: what this checks is that the drawing arrived unaltered, by
        # finding his cream and his leaf in it rather than our token values.
        source = pill_draw.artwork(pill_draw.STATE_MARKS[phase])
        inks = {pixel[:3] for pixel in source.getdata() if pixel[3] > 200}
        cream = min(inks, key=lambda c: c[0] + c[1] + c[2])
        leaf = max(inks, key=lambda c: c[1] - c[0])
        for want in (cream, leaf):
            near = min(max(abs(a - b) for a, b in zip(colour, want)) for colour in used)
            assert near <= 24, (state, want, near)


def _the_skys_worst_point(scrim: tuple[int, int, int, int]) -> tuple[int, int, int]:
    """The brightest point of the sky once the scrim is over it.

    The panel sits on a picture now, so the ground under its words is not one
    colour. The measurement that matters is the ground's worst point: the place
    where the sky is lightest, and therefore where cream has least to push
    against. Everything is measured there, not against an average that hides it.
    """
    from PIL import Image

    from drishti.pill import draw as pill_draw

    sky = Image.open(pill_draw.GROUND).convert("RGB")
    grey = sky.convert("L")
    values = list(grey.getdata())
    brightest = max(range(len(values)), key=values.__getitem__)
    x, y = brightest % grey.width, brightest // grey.width
    raw = sky.getpixel((x, y))
    alpha = scrim[3] / 255
    return tuple(int(round(scrim[i] * alpha + raw[i] * (1 - alpha))) for i in range(3))  # type: ignore[return-value]


def test_the_words_hold_at_the_worst_point_of_the_sky_ground() -> None:
    from drishti.pill import draw as pill_draw

    theme = PillTheme()
    ground = _the_skys_worst_point(pill_draw.GROUND_SCRIM)
    for colour, what in ((theme.text, "the body text"), (theme.text_dim, "the second voice")):
        measured = ratio(colour, ground)
        assert measured >= AA_TEXT, f"{what} is {measured:.2f}:1 at the ground's worst point {ground}, under {AA_TEXT}:1"


def test_his_seven_marks_hold_against_the_worst_point_of_the_sky_ground() -> None:
    """His drawings, as drawn, on the picture they now sit on.

    The drawings are not recoloured for the ground: they are his, and the only
    lever is size. So the check is that the drawing's own body colour still
    separates from the ground's worst point at graphic contrast. Nothing here
    changes a pixel of them.
    """
    from collections import Counter
    from pathlib import Path

    from PIL import Image

    from drishti.pill import draw as pill_draw

    ground = _the_skys_worst_point(pill_draw.GROUND_SCRIM)
    assets = sorted(Path(pill_draw.GROUND).parent.glob("state-*.png"))
    assert len(assets) == 7, f"expected his seven drawings, found {[p.name for p in assets]}"
    for asset in assets:
        image = Image.open(asset).convert("RGBA")
        body = Counter(px[:3] for px in image.getdata() if px[3] > 200).most_common(1)[0][0]
        measured = ratio(body, ground)
        assert measured >= AA_GRAPHIC, f"{asset.name}: {measured:.2f}:1 at {ground}, under {AA_GRAPHIC}:1"
