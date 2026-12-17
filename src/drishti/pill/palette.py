"""The brand palette, and nothing else.

Every colour the pill draws comes from this file. It exists so a colour cannot be
picked by eye and drift: the widget's theme, the living mark and the design
preview all read from here, and a test asserts that no colour outside the palette
reaches the screen.

The sheet:

* ink       #151B2B  - the pill's body, and the pupil's fill
* cream     #FBF1DE  - text, and the marks that must stay legible
* marigold  #E9A13B  - live listening state
* kumkum    #C2402E  - error
* leaf      #1E5B45  - the lens fill
"""

from __future__ import annotations

INK = "#151B2B"
CREAM = "#FBF1DE"
MARIGOLD = "#E9A13B"
KUMKUM = "#C2402E"
LEAF = "#1E5B45"

PALETTE: dict[str, str] = {
    "ink": INK,
    "cream": CREAM,
    "marigold": MARIGOLD,
    "kumkum": KUMKUM,
    "leaf": LEAF,
}

# A drop shadow is the one thing on screen that is not a brand colour: it is the
# absence of light, not a paint.
SHADOW = (0, 0, 0)


def rgb(hex_colour: str) -> tuple[int, int, int]:
    value = hex_colour.lstrip("#")
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


def rgba(hex_colour: str, alpha: int = 255) -> tuple[int, int, int, int]:
    r, g, b = rgb(hex_colour)
    return (r, g, b, max(0, min(255, alpha)))


def palette_rgbs() -> set[tuple[int, int, int]]:
    return {rgb(value) for value in PALETTE.values()}


def luminance(colour: tuple[int, int, int]) -> float:
    """WCAG relative luminance, 0..1."""

    def channel(value: int) -> float:
        c = value / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(v) for v in colour[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    """WCAG contrast ratio between two colours, 1..21."""
    la, lb = luminance(a), luminance(b)
    lighter, darker = max(la, lb), min(la, lb)
    return (lighter + 0.05) / (darker + 0.05)
