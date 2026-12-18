"""What a press on the panel landed on, worked out from the geometry it was drawn with.

The panel is one bitmap in a layered window, so there are no child controls to click: a
press arrives as a point, and something has to say which row that point is in. That
something is here, and it reads the same numbers the painter drew with - `panel_geometry`
and the row boxes - so the answer cannot drift from the picture the person is looking at.

Pure: no window, no Windows, no drawing. The tests press points against a real geometry.
"""

from __future__ import annotations

from typing import Any

from .draw import _row_box, geometry_float
from .model import MODES
from .theme import PillTheme

GEAR = "gear"
MIC = "mic"
NOTHING = ""

# The gear's size at scale 1.0, in device-independent pixels. It is the painter's own
# number: `_draw_header` draws it 16 wide, so a press on it is 16 wide too.
GEAR_SIZE = 16


def mode_target(mode: str) -> str:
    """The name a press on one mode tab answers with."""
    return f"mode:{mode}"


def hit_test(geometry: dict[str, Any], theme: PillTheme, x: float, y: float) -> str:
    """The thing at this point: "gear", "mic", "mode:drive", or "" for the background.

    Rows are checked in the order a person would expect to hit them: the gear first,
    because it is small and sits inside the header, then the voice row, then the mode
    track. A point outside the panel is nothing, and so is a point in a gap.
    """
    scale = theme.scale
    pad = theme.padding_x * scale
    width = theme.width * scale

    # The gear: right-hand end of the header, vertically centred in it.
    gear = GEAR_SIZE * scale
    gear_x0 = width - pad - gear
    header_y = geometry_float(geometry, "header_y") * scale
    header_cy = header_y + (theme.header_h * scale) / 2
    if gear_x0 <= x <= gear_x0 + gear and header_cy - gear / 2 <= y <= header_cy + gear / 2:
        return GEAR

    # The voice row: the row that says what to do, and the mic that would listen.
    voice = _row_box(theme, geometry_float(geometry, "voice_y") * scale, geometry_float(geometry, "voice_h") * scale)
    if voice[0] <= x <= voice[2] and voice[1] <= y <= voice[3]:
        return MIC

    # The mode track: three tabs, equal width, inside its own inner margin.
    track = _row_box(theme, geometry_float(geometry, "mode_y") * scale, theme.mode_h * scale)
    if track[0] <= x <= track[2] and track[1] <= y <= track[3]:
        inner = 3 * scale
        span = (track[2] - track[0] - inner * 2) / len(MODES)
        if span <= 0:
            return NOTHING
        index = int((x - track[0] - inner) // span)
        if 0 <= index < len(MODES):
            return mode_target(MODES[index])
    return NOTHING
