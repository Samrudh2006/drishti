"""The pill's one source of truth for geometry and colour.

Every pixel the widget draws comes from this file, including the design preview
image. That is the point: the preview is the widget's own rendering, so what the
user approves is what will appear on his screen, not an illustration of it.

Sizes are in device-independent pixels at 100% scaling. The window multiplies by
the display's scale factor, and the preview renders at 2x so the edges are clean.

The surface is the eye. At rest it is the eye and nothing else; when there is
something to say it grows downwards - a caption under the eye, then the task's
own card - and when the task is over it collapses back to the eye. So `height` is
the resting surface and `height_for` is the one that carries content.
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
# The second voice: a reason, a step that has not run yet. It was 150 when the
# panel was flat ink, and it held there. Under a scrim the ground is lighter than
# the ink, so 150 measured 3.68:1 at the ground's worst point - under AA. At 190 it
# measures 4.85:1 there and 8.92:1 on the ink, and it is still plainly the second
# voice beside full cream.
DIM = rgba(CREAM, 190)


@dataclass(frozen=True)
class PillTheme:
    """Geometry and colour for the pill, at 100% scale."""

    # The surface. It is the eye's own box at rest and the full width once there is
    # something to say, and the eye is centred in it at both, so the eye never moves
    # on screen: the surface opens around it rather than the eye sliding inside it.
    width: int = 420
    # The resting box: the eye and a margin, and no bar. A 420-wide strip with an eye
    # in the middle of it is a bar parked across the top of the screen, which is the
    # thing he said no tool should do.
    rest_margin: int = 6
    # The resting surface: the eye and the margin around it, and nothing else.
    height: int = 112
    # Square corners on the card and on the decision buttons: the spacing does the
    # separating, not a radius. He asked for a square box plainly.
    radius: int = 0
    inner_radius: int = 0
    padding_x: int = 16
    padding_y: int = 14

    # -- the living eye ----------------------------------------------------
    # The eye is the interface, so it is the size of a thing you look at rather
    # than the size of an icon: 148 x 84 at 100%, which is four times the area of
    # the 68 x 36 header mark it replaces. Every length below is a fraction of the
    # box's height, so the same eye keeps its structure at 84 px and at 400.
    eye_w: int = 148
    eye_h: int = 84
    # Drawn at twice the box and reduced once: a curve this size still has no other
    # way to keep an edge in a layered window, and 2x costs a third of what 3x does.
    eye_ss: int = 2
    # The lid band, the hairline inside it, the iris, the ring around it, his
    # marigold accent along the lower lid, and the catchlight.
    eye_lid: float = 0.12
    eye_rim: float = 0.022
    eye_iris: float = 0.395
    eye_ring: float = 1.20
    eye_ring_width: float = 0.085
    eye_accent: float = 0.055
    eye_glint: float = 0.17
    # The error state's lid: narrowed, never shut. A shut eye on a failure reads as
    # asleep, which is the one thing it must not say.
    eye_open_error: float = 0.62
    # The idle drift, as a fraction of the box, and the pointer's own pull on it.
    eye_drift: float = 0.03
    eye_drift_y: float = 0.02
    eye_cursor: float = 0.06
    eye_drift_seconds: float = 9.0
    # How fast the listening pupil opens, how fast the thinking ring turns, how long
    # one acting pass takes, and how long the done eye takes to settle.
    eye_dilate_seconds: float = 0.25
    eye_spin: float = 0.9
    eye_sweep_seconds: float = 0.55
    eye_settle_seconds: float = 0.8
    # His eye's own colours, sampled from `assets/state-hold.png`: the lid and the
    # pupil are the same pine, the iris is his teal, and the accent is the marigold
    # he painted along the lower-right lid. They are his drawing's colours rather
    # than the brand's five, because this is his eye and not a shape of ours, and a
    # test samples the file and fails if these drift away from it.
    eye_lid_colour: str = "#003329"
    eye_iris_colour: str = "#16795B"
    eye_accent_colour: str = "#F0A62E"
    # Waiting for an answer is a deeper amber than listening: the same family, a
    # stop rather than a breath.
    eye_approval_colour: str = "#DB7F36"

    # -- the caption -------------------------------------------------------
    # The line under the eye: what it heard, what it is saying, or why it stopped.
    # It is the only text on a surface that has no task to show.
    caption_gap: int = 8
    caption_pad: int = 8
    caption_line_h: int = 18
    caption_max_lines: int = 3
    # A scrim under the words, because they sit on the person's desktop and not on
    # a panel: cream on a white page is unreadable, and this is the smallest dark
    # ground that makes the sentence readable on anything.
    caption_scrim: tuple[int, int, int, int] = rgba(INK, 205)

    # -- the task's card ---------------------------------------------------
    row_gap: int = 8
    now_card_pad: int = 10
    now_head_h: int = 30
    # The task's name wraps: a name cut at 36 of 41 characters is not a name. Two
    # lines is the ceiling - the head grows to hold them, and a third line is cut,
    # not grown, so a long instruction cannot push the surface past its own height.
    title_line_h: int = 18
    title_lines_max: int = 2
    # A failed row's reason wraps under the row and the row grows with it: the
    # sentence that says why is the one thing in the panel that may not be cut.
    reason_line_h: int = 16
    # A step row is as tall as the tallest of his drawings needs: the plan's arc
    # stands 27.5 at the 44 px width, so 30 leaves it a pixel clear above and below.
    step_h: int = 30
    queue_h: int = 22
    footer_h: int = 16
    # The rows that carry a surface of their own: the task's card and the buttons.
    row_fill: tuple[int, int, int, int] = rgba(INK, 236)
    row_border: tuple[int, int, int, int] = rgba(CREAM, 26)
    # The hairline that joins the step marks: structure, not decoration.
    connector: tuple[int, int, int, int] = rgba(CREAM, 44)
    # The settings affordance. Nothing on this surface is clickable yet, so it is
    # drawn only where it is true: the mode word in the card's footer, and the gear
    # on the icon rather than here.
    gear: tuple[int, int, int, int] = rgba(CREAM, 175)
    # The camera indicator: on screen exactly while the lens is open.
    camera_size: int = 20
    camera_colour: tuple[int, int, int, int] = MARIGOLD_RGBA

    # One catchlight pulse: how long it lasts and how far the light lifts. It is a
    # press, not a glow - a quick rise and a slower settle - so it is short enough
    # to read as one action and long enough to be seen at sixty frames a second.
    pulse_seconds: float = 0.22
    pulse_lift: float = 0.55
    pulse_rise: float = 0.28  # the share of the pulse spent rising

    # A step row's mark: his drawing, sized on the drawing and not on its square.
    # The asset is a 506 px square with the eye drawn 460 wide and 241 tall, so a
    # 26 px square box drew the eye 24 by 13 - a bead, which is what he saw. The
    # box is the eye's own 44 by 26 now, and the drawing is fitted by its width.
    row_mark_w: int = 20
    row_mark_h: int = 20

    # The surface's type scale, in device-independent pixels at 100%: one number
    # per role, so a size cannot be invented at the call site and the whole surface
    # scales as one thing at 125%.
    type_scale: dict[str, int] = field(
        default_factory=lambda: {
            "caption": 15,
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
    # The running step's time is the live colour, because it is the one number on
    # the card that is still moving.
    step_time_live: tuple[int, int, int, int] = MARIGOLD_RGBA

    # Placement: top centre, this far below the top of the work area.
    margin_top: int = 24
    max_transcript: int = 120
    max_steps: int = 4
    # The tallest the surface is allowed to get, at 100% scaling. It is not a
    # layout rule but a share of the desktop: this floats over someone's work, and
    # a plan with a long queue should cost fewer visible steps rather than cover
    # the screen. Past this the last rows fold into the "+N more" line, so the card
    # stays whole and readable instead of clipped.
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

    def px_rest_width(self) -> int:
        """The resting box's width: the eye and its margin, and no reserved space."""
        return int(round((self.eye_w + self.rest_margin * 2) * self.scale))

    def px_eye(self) -> tuple[int, int]:
        """The living eye's box in pixels, at this theme's scale."""
        return (int(round(self.eye_w * self.scale)), int(round(self.eye_h * self.scale)))

    def px_row_mark(self) -> int:
        """The row mark's width: the eye's own width, which is what sets its size."""
        return int(round(self.row_mark_w * self.scale))

    def px_row_mark_h(self) -> int:
        """The row mark's nominal height. The drawing may stand a little taller."""
        return int(round(self.row_mark_h * self.scale))

    def height_for(self, model: "PillModel | None" = None) -> int:
        """The surface's height for this state: the resting eye, or the eye with its content."""
        from .draw import panel_height
        from .model import PillModel as Model

        if isinstance(model, Model):
            return int(round(panel_height(model, self)))
        return self.height

    def plan_height(self, step_count: int, queued: int = 0) -> int:
        """The panel with a task of this many steps, and this many waiting behind it.

        The eye redesign rewrote `draw.py` around `height_for` and dropped this on the
        way past; the page's hero check still asks the question it answers, and so does
        anyone sizing a panel before they have a model.
        """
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
        """The point size of one role's words, already multiplied by the scale."""
        return int(round(self.type_scale.get(row, self.font_small) * self.scale))

    def scaled(self, scale: float) -> PillTheme:
        from dataclasses import replace

        return replace(self, scale=scale)


def preview_theme(scale: float = 2.0) -> PillTheme:
    """The theme the design preview renders at: 2x, so the edges read cleanly."""
    return PillTheme().scaled(scale)
