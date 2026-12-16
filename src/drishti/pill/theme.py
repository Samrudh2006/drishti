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

# Colours are RGBA. The pill is dark and translucent over whatever is behind it.
INK = (242, 244, 247, 255)
DIM = (150, 158, 170, 255)
ACCENT = (94, 208, 154, 255)  # listening: a live green, not a brand colour
WARN = (232, 176, 84, 255)
BAD = (226, 110, 110, 255)
STEP_DONE = (120, 200, 160, 255)


@dataclass(frozen=True)
class PillTheme:
    """Geometry and colour for the pill, at 100% scale."""

    # The pill itself.
    width: int = 420
    height: int = 64
    radius: int = 26
    padding_x: int = 18
    background: tuple[int, int, int, int] = (22, 24, 28, 226)
    border: tuple[int, int, int, int] = (255, 255, 255, 26)
    shadow: tuple[int, int, int, int] = (0, 0, 0, 90)

    # The living mark: an eye whose lens is the pupil. Every number the mark
    # uses lives here, so the widget and the preview cannot drift apart.
    mark_size: int = 26
    mark_lens: tuple[int, int, int, int] = INK
    mark_acting: tuple[int, int, int, int] = (206, 220, 240, 255)
    mark_error: tuple[int, int, int, int] = (226, 110, 110, 255)
    pupil_fill: tuple[int, int, int, int] = (20, 22, 26, 255)
    pupil_ring: tuple[int, int, int, int] = ACCENT
    pupil_radius: float = 0.26
    pupil_error: float = 0.62
    lens_listening: float = 1.12
    lens_error: float = 0.86
    drift: float = 0.42
    sweep: float = 0.34
    sweep_seconds: float = 1.7
    blink_seconds: float = 0.18

    # The microphone mark, drawn as shapes so there is no image asset to ship.
    icon_size: int = 22
    icon_body: tuple[int, int, int, int] = INK
    icon_muted: tuple[int, int, int, int] = BAD

    # The live waveform: one bar per level sample, drawn from real microphone RMS.
    wave_bars: int = 28
    wave_width: int = 3
    wave_gap: int = 3
    wave_min: int = 3
    wave_max: int = 26
    wave_colour: tuple[int, int, int, int] = ACCENT
    wave_idle_colour: tuple[int, int, int, int] = (92, 98, 108, 255)

    # Text.
    font_family: str = "Segoe UI"
    font_size: int = 15
    font_small: int = 13
    text: tuple[int, int, int, int] = INK
    text_dim: tuple[int, int, int, int] = DIM
    confirm: tuple[int, int, int, int] = (255, 255, 255, 255)

    # The stop control, at the right end of the pill once a plan is running.
    stop_size: int = 22
    stop_colour: tuple[int, int, int, int] = (232, 232, 236, 255)
    stop_hover: tuple[int, int, int, int] = BAD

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

    def wave_span(self) -> int:
        """Width taken by the waveform, including its gaps."""
        return self.wave_bars * self.wave_width + (self.wave_bars - 1) * self.wave_gap

    def height_for(self, model: "PillModel | None" = None) -> int:
        """The pill grows only for the plan, because that is the only state with a list."""
        from .model import PillModel as Model

        if isinstance(model, Model) and model.phase == "plan":
            return self.plan_height(len(model.steps))
        return self.height

    def plan_height(self, step_count: int) -> int:
        rows = max(1, min(step_count, self.max_steps))
        return self.height + 14 + rows * 22

    def font(self, size: int | None = None) -> tuple[str, int]:
        return (self.font_family, int(round((size or self.font_size) * self.scale)))

    def scaled(self, scale: float) -> PillTheme:
        from dataclasses import replace

        return replace(self, scale=scale)


def preview_theme(scale: float = 2.0) -> PillTheme:
    """The theme the design preview renders at: 2x, so the edges read cleanly."""
    return PillTheme().scaled(scale)
