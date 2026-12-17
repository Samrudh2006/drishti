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
# The second voice: the helper line, a reason, a step that has not run yet.
# It was 150 when the panel was flat ink, and it held there. Under the sky the
# ground is lighter than the ink, so 150 measured 3.68:1 at the ground's worst
# point - under AA. At 190 it measures 4.85:1 there and 8.92:1 on the ink, and
# it is still plainly the second voice beside full cream.
DIM = rgba(CREAM, 190)


@dataclass(frozen=True)
class PillTheme:
    """Geometry and colour for the pill, at 100% scale."""

    # The pill itself. It is a panel now, not a strip: a header, the row you
    # speak through, the row that says which mode the run is in, and then the
    # task and its steps. `height` is the resting panel - the one with no task -
    # and `height_for` grows it by the task's own rows.
    width: int = 420
    height: int = 175
    # Square corners, on the panel and on every grouping inside it: the spacing
    # does the separating, not a radius. He asked for a square box plainly.
    radius: int = 0
    inner_radius: int = 0
    padding_x: int = 16
    padding_y: int = 14
    # Opaque, not 88%: the panel now sits at the top of the screen, over whatever
    # window's title bar is behind it, and a see-through body lets that title bar's
    # words show through and makes the panel read as part of the app underneath.
    background: tuple[int, int, int, int] = rgba(INK, 255)
    # The ground is either the flat ink above or a picture under a scrim. The flat
    # ink stays as the fallback: a surface that cannot take a picture, or a build
    # that ships without it, draws the same panel on the same colour.
    background_image: str | None = None
    background_scrim: tuple[int, int, int, int] | None = None
    border: tuple[int, int, int, int] = rgba(CREAM, 30)
    shadow: tuple[int, int, int, int] = (0, 0, 0, 90)

    # -- the panel's rows ---------------------------------------------------
    # Every height below is a row of the panel, at 100% scaling. The rows are
    # laid out top to bottom in `draw.panel_geometry`, which is the one place
    # that decides where anything sits, so a test can assert the panel's shape
    # without a screen and the drawing code cannot invent a second answer.
    header_h: int = 46
    voice_h: int = 38
    mode_h: int = 26
    note_h: int = 15
    row_gap: int = 8
    note_gap: int = 6
    section_gap: int = 10
    now_label_h: int = 16
    now_card_pad: int = 10
    now_head_h: int = 30
    # The task's name wraps: a name cut at 36 of 41 characters is not a name,
    # and the prefix that made it longer is not the cause. Two lines is the
    # ceiling - the head grows to hold them, and a third line is cut, not grown,
    # so a long instruction cannot push the panel past its own height.
    title_line_h: int = 18
    title_lines_max: int = 2
    # A failed row's reason wraps under the row and the row grows with it: the
    # sentence that says why is the one thing in the panel that may not be cut.
    reason_line_h: int = 16
    # A step row is as tall as the tallest of his drawings needs: the plan's arc
    # stands 27.5 at the 44 px width, so 30 leaves it a pixel clear above and below.
    step_h: int = 30
    queue_h: int = 22
    # The mode row's segments: three, one per mode the run can be in.
    modes: tuple[str, ...] = ("dry-run", "background", "drive")
    # The rows that carry a surface of their own: the voice row and the task.
    row_fill: tuple[int, int, int, int] = rgba(CREAM, 9)
    row_border: tuple[int, int, int, int] = rgba(CREAM, 26)
    track_fill: tuple[int, int, int, int] = rgba(CREAM, 10)
    track_border: tuple[int, int, int, int] = rgba(CREAM, 22)
    # The active mode is filled with cream and its words are ink: the one thing
    # on the panel that says whether a run will touch the machine has to be the
    # most legible thing on it, not the quietest.
    active_fill: tuple[int, int, int, int] = CREAM_RGBA
    active_text: tuple[int, int, int, int] = INK_RGBA
    idle_text: tuple[int, int, int, int] = rgba(CREAM, 165)
    # The state word in the header, and the dot beside it.
    state_live: tuple[int, int, int, int] = MARIGOLD_RGBA
    state_quiet: tuple[int, int, int, int] = CREAM_RGBA
    state_stopped: tuple[int, int, int, int] = rgba(CREAM, 165)
    state_error: tuple[int, int, int, int] = KUMKUM_RGBA
    # The key badge: a hairline box with the keys in it.
    chip_border: tuple[int, int, int, int] = rgba(CREAM, 70)
    chip_text: tuple[int, int, int, int] = rgba(CREAM, 210)
    # The hairline between the mode row and the task, and the line that joins
    # the step marks: structure, not decoration, so both are a low-alpha cream.
    divider: tuple[int, int, int, int] = rgba(CREAM, 26)
    connector: tuple[int, int, int, int] = rgba(CREAM, 44)
    # The settings affordance at the top right.
    gear: tuple[int, int, int, int] = rgba(CREAM, 175)
    # The microphone's ring: the live colour, because the mic is what the user
    # presses to be heard, and it is the same marigold as the listening state.
    mic_ring: tuple[int, int, int, int] = rgba(MARIGOLD, 220)
    # The waveform inside the voice row: fewer bars than the standalone strip,
    # because the row also holds the mic and the key badge.
    voice_bars: int = 20

    # The living mark: a round lens with an iris ring, a dark pupil and a
    # catchlight. Every number the mark uses lives here, so the widget and the
    # preview cannot drift apart, and every one of them is a fraction of the box
    # the mark is drawn in, so the same lens keeps its structure at 18 px and at
    # 280 px.
    mark_size: int = 36
    mark_size_125: int = 48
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

    # A step row's mark: his drawing, sized on the drawing and not on its square.
    # The asset is a 506 px square with the eye drawn 460 wide and 241 tall, so a
    # 26 px square box drew the eye 24 by 13 - a bead, which is what he saw. The
    # box is the eye's own 44 by 26 now, and the drawing is fitted by its width,
    # so the eye comes out 44 by 23 (the plan's arc 44 by 27.5).
    row_mark_w: int = 44
    row_mark_h: int = 26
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

    # The panel's type scale, in device-independent pixels at 100%: one number
    # per row, so a size cannot be invented at the call site and the whole panel
    # scales as one thing at 125%.
    type_scale: dict[str, int] = field(
        default_factory=lambda: {
            "name": 14,
            "state": 12,
            "prompt": 14,
            "chip": 10,
            "mode": 12,
            "note": 11,
            "label": 11,
            "title": 15,
            "clock": 12,
            "step": 13,
            "time": 12,
        }
    )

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
    # The Stop control in the Now card's head. The task's name wraps against the
    # same edge this button leaves, so the two numbers live together.
    stop_w: int = 60
    stop_h: int = 22

    # Placement: top centre, this far below the top of the work area.
    margin_top: int = 24
    max_transcript: int = 96
    max_steps: int = 4
    # The tallest the panel is allowed to get, at 100% scaling. It is not a
    # layout rule but a share of the desktop: the panel floats over someone's
    # work, and a plan with a long queue should cost fewer visible steps rather
    # than cover the screen. Past this the last rows fold into the "+N more"
    # line, so the panel stays whole and readable instead of clipped.
    max_height: int = 420

    scale: float = 1.0
    extra: dict[str, str] = field(default_factory=dict)

    # -- derived, so the drawing code never invents a number -----------------
    @property
    def px_width(self) -> int:
        return int(round(self.width * self.scale))

    @property
    def px_max_height(self) -> int:
        return int(round(self.max_height * self.scale))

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
        """The header mark: 36 at 100%, and the 48 he named for a 125% display.

        36 x 1.25 is 45, and he asked for 48 at 125%, which is the size that keeps
        his artwork crisp on a scaled display, so the scaled size follows his
        number rather than the arithmetic.
        """
        if self.scale >= 1.25:
            return int(round(self.mark_size_125 * (self.scale / 1.25)))
        return int(round(self.mark_size * self.scale))

    def px_row_mark(self) -> int:
        """The row mark's width: the eye's own width, which is what sets its size."""
        return int(round(self.row_mark_w * self.scale))

    def px_row_mark_h(self) -> int:
        """The row mark's nominal height. The drawing may stand a little taller."""
        return int(round(self.row_mark_h * self.scale))

    def wave_span(self) -> int:
        """Width taken by the waveform, including its gaps."""
        return self.wave_bars * self.wave_width + (self.wave_bars - 1) * self.wave_gap

    def height_for(self, model: "PillModel | None" = None) -> int:
        """The panel's height for this state: the resting panel, or the panel with its task."""
        from .draw import panel_height
        from .model import PillModel as Model

        if isinstance(model, Model):
            return int(round(panel_height(model, self)))
        return self.height

    def plan_height(self, step_count: int, queued: int = 0) -> int:
        """The panel with a task of this many steps, and this many waiting behind it."""
        from .model import PillModel

        # The step's name, not a Step: `plan` takes the words and builds the steps,
        # and it str()s whatever it is given, so a Step here made every sample step
        # carry the dataclass's own repr as its text.
        steps = [f"step {index + 1}" for index in range(max(1, step_count))]
        model = PillModel().plan(steps, queue=[f"queued {index + 1}" for index in range(queued)] if queued else None)
        return self.height_for(model)

    def font(self, size: int | None = None) -> tuple[str, int]:
        return (self.font_family, int(round((size or self.font_size) * self.scale)))

    def size(self, row: str) -> int:
        """The point size of one row's words, already multiplied by the scale."""
        return int(round(self.type_scale.get(row, self.font_small) * self.scale))

    def scaled(self, scale: float) -> PillTheme:
        from dataclasses import replace

        return replace(self, scale=scale)


def preview_theme(scale: float = 2.0) -> PillTheme:
    """The theme the design preview renders at: 2x, so the edges read cleanly."""
    return PillTheme().scaled(scale)
