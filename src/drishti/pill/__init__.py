"""The listening pill: what Drishti shows on screen while it hears and acts.

`theme` holds every number and colour; `model` holds the state; `draw` renders it
with Pillow (the widget and the design preview use the same function); `win` puts
it on a Windows desktop as a click-through, never-focus, never-captured window.
"""

from .draw import render, render_scaled
from .model import HOLD_TEXT, MUTED_TEXT, PillModel, Step, clean_transcript
from .theme import PillTheme, preview_theme

__all__ = [
    "HOLD_TEXT",
    "MUTED_TEXT",
    "PillModel",
    "PillTheme",
    "Step",
    "clean_transcript",
    "preview_theme",
    "render",
    "render_scaled",
]
