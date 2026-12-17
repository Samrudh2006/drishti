"""The pill's one source of truth for geometry and colour.

Every pixel the widget draws comes from this file, including the design preview
image. That is the point: the preview is the widget's own rendering, so what the
user approves is what will appear on his screen, not an illustration of it.

Sizes are in device-independent pixels at 100% scaling. The window multiplies by
the display's scale factor, and the preview renders at 2x so the edges are clean.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .model import PillModel

# Every colour below is a brand colour with an alpha, or a shadow. Nothing is
# picked by eye: `pill/palette.py` is the only source, and a test asserts it.
from .palette import CREAM, INK, KUMKUM, LEAF, MARIGOLD, rgba

INK_RGBA = rgba(INK, 255)
CREAM_RGBA = rgba(CREAM, 255)
MARIGOLD_RGBA = rgba(MARIGOLD, 255)
KUMKUM_RGBA = rgba(KUMKUM, 255)
LEAF_RGBA = rgba(LEAF, 255)
DIM = rgba(CREAM, 150)


@dataclass(frozen=True)
class PillTheme:
    """Geometry and colour for the pill, at 100% scale."""

    # The pill itself.
    width: int = 420
    height: int = 64
    radius: int = 26
    padding_x: int = 18
    background: tuple[int, int, int, int] = rgba(INK, 226)
    border: tuple[int, int, int, int] = rgba(CREAM, 30)
    shadow: tuple[int, int, int, int] = (0, 0, 0, 90)

    # The living mark: a round lens with an iris ring, a dark pupil and a
    # catchlight. Every number the mark uses lives here, so the widget and the
    # preview cannot drift apart, and every one of them is a fraction of the box
    # the mark is drawn in, so the same lens keeps its structure at 18 px and at
    # 280 px.
    mark_size: int = 30
    mark_lens: tuple[int, int, int, int] = CREAM_RGBA
    mark_acting: tuple[int, int, int, int] = CREAM_RGBA
    mark_error: tuple[int, int, int, int] = KUMKUM_RGBA
    # The lens is leaf and the pupil is ink. The cream iris ring and the catchlight
    # are what separate them, so both are fractions of the mark and not fixed
    # pixels: at 30 px they are one or two pixels and read, and at 280 px they have
    # to grow with the lens or the whole mark flattens into one green disc. Cream
    # against leaf is 7.10:1, which is the edge the shape is carried by.
    mark_lens_fill: tuple[int, int, int, int] = LEAF_RGBA
    pupil_fill: tuple[int, int, int, int] = INK_RGBA
    # The lens: a circle, a little flatter than one when it closes and a little
    # taller when it opens.
    mark_aspect: float = 0.94
    # The iris ring and the pupil inside it, as fractions of the lens's radius.
    mark_iris: float = 0.44
    mark_pupil: float = 0.62
    # The catchlight: where it sits on the lens, up and to the left, and how big it
    # is. It sits in the gap between the iris ring and the rim, which is the only
    # place it can be a separate cluster at 30 px: further out, its own edge lands
    # inside the rim's band and it reads as a notch in the rim at every size. Its
    # radius never goes below one pixel.
    mark_glint_x: float = 0.50
    mark_glint_y: float = 0.46
    mark_glint: float = 0.13
    # The rim and the iris ring, as a fraction of the mark's width. This is the
    # number that keeps the mark reading the same at every size.
    mark_rim: float = 0.075
    pupil_scale: float = 1.0
    pupil_error: float = 0.62
    pupil_listening: float = 1.06
    lens_listening: float = 1.12
    lens_error: float = 0.86
    drift: float = 0.42
    sweep: float = 0.34
    sweep_seconds: float = 1.7
    blink_seconds: float = 0.18
    # One catchlight pulse: how long it lasts and how far the light lifts. It is a
    # press, not a glow - a quick rise and a slower settle - so it is short enough
    # to read as one action and long enough to be seen at 30 frames a second.
    pulse_seconds: float = 0.22
    pulse_lift: float = 0.55
    pulse_rise: float = 0.28  # the share of the pulse spent rising

    # A step row's icon. The row is 24 px tall, so 18 is as large as the mark can
    # be without one row's icon touching the next.
    row_mark_size: int = 18
    # The camera indicator: on screen exactly while the lens is open.
    camera_size: int = 20
    camera_colour: tuple[int, int, int, int] = MARIGOLD_RGBA

    # The microphone mark, drawn as shapes so there is no image asset to ship.
    icon_size: int = 22
    icon_body: tuple[int, int, int, int] = CREAM_RGBA
    icon_muted: tuple[int, int, int, int] = KUMKUM_RGBA

    # The live waveform: one bar per level sample, drawn from real microphone RMS.
    wave_bars: int = 28
    # Wide bars with a narrow gap: at 3px with 3px gaps the waveform reads as a
    # row of dots, which is the one thing a level meter must not look like.
    wave_width: int = 4
    wave_gap: int = 2
    wave_min: int = 4
    wave_max: int = 26
    # Listening is marigold, not leaf: leaf against ink measures 2.16:1 and the
    # waveform is information, so it has to be readable at 3 px.
    wave_colour: tuple[int, int, int, int] = MARIGOLD_RGBA
    wave_idle_colour: tuple[int, int, int, int] = rgba(CREAM, 110)

    # Text.
    font_family: str = "Segoe UI"
    font_size: int = 15
    font_small: int = 13
    text: tuple[int, int, int, int] = CREAM_RGBA
    text_dim: tuple[int, int, int, int] = DIM
    confirm: tuple[int, int, int, int] = CREAM_RGBA
    step_done: tuple[int, int, int, int] = CREAM_RGBA
    step_running: tuple[int, int, int, int] = MARIGOLD_RGBA
    # 140 read 4.48:1 on a white desktop, just under AA for text; 155 clears it
    # (5.11:1) while still reading as the quietest line in the plan.
    step_pending: tuple[int, int, int, int] = rgba(CREAM, 155)

    # The stop control, at the right end of the pill once a plan is running.
    stop_size: int = 22
    stop_colour: tuple[int, int, int, int] = CREAM_RGBA
    stop_hover: tuple[int, int, int, int] = KUMKUM_RGBA

    # Placement: bottom centre, this far above the bottom edge.
    margin_bottom: int = 72
    max_transcript: int = 96
    max_steps: int = 4

    scale: float = 1.0
    extra: dict[str, str] = field(default_factory=dict)

    # -- derived, so the drawing code never invents a number -----------------
    @property
    def px_width(self) -> int:
        return int(round(self.width * self.scale))

    @property
    def px_height(self) -> int:
        return int(round(self.height * self.scale))

    @property
    def px_radius(self) -> int:
        return int(round(self.radius * self.scale))

    @property
    def px_padding(self) -> int:
        return int(round(self.padding_x * self.scale))

    def px_mark(self) -> int:
        return int(round(self.mark_size * self.scale))

    def px_row_mark(self) -> int:
        return int(round(self.row_mark_size * self.scale))

    def wave_span(self) -> int:
        """Width taken by the waveform, including its gaps."""
        return self.wave_bars * self.wave_width + (self.wave_bars - 1) * self.wave_gap

    def height_for(self, model: "PillModel | None" = None) -> int:
        """The pill grows only for the plan, because that is the only state with a list."""
        from .model import PillModel as Model

        if isinstance(model, Model) and model.phase == "plan":
            # A stopped row carries its reason on a second line, so it is taller.
            shown = model.steps[: self.max_steps]
            extra = sum(14 for step in shown if step.state == "failed" and step.reason)
            return self.plan_height(len(model.steps), queued=len(model.queue)) + extra
        return self.height

    def plan_height(self, step_count: int, queued: int = 0) -> int:
        rows = max(1, min(step_count, self.max_steps))
        # One more row when something is waiting behind this plan: the pill has to
        # have room for the sentence that says so.
        extra = 22 if queued else 0
        # Header row, the "Now" label, then one 24px row per step.
        return 76 + rows * 24 + 14 + extra

    def font(self, size: int | None = None) -> tuple[str, int]:
        return (self.font_family, int(round((size or self.font_size) * self.scale)))

    def scaled(self, scale: float) -> PillTheme:
        from dataclasses import replace

        return replace(self, scale=scale)


def preview_theme(scale: float = 2.0) -> PillTheme:
    """The theme the design preview renders at: 2x, so the edges read cleanly."""
    return PillTheme().scaled(scale)
