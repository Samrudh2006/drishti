"""The brand palette, re-exported from `drishti.brand`.

The colours themselves live one level up, in `drishti.brand`, because the pill is
not the only thing that draws in them: the annotation ink and the scripts that make
the README's pictures use the same five. One file defines them; everything else
imports them, and this module keeps the name the pill has always used.
"""

from __future__ import annotations

from ..brand import (  # noqa: F401  (re-exported for the pill's own imports)
    CREAM,
    INK,
    KUMKUM,
    LEAF,
    MARIGOLD,
    PALETTE,
    SHADOW,
    contrast,
    luminance,
    palette_rgbs,
    rgb,
    rgba,
)

__all__ = [
    "CREAM",
    "INK",
    "KUMKUM",
    "LEAF",
    "MARIGOLD",
    "PALETTE",
    "SHADOW",
    "contrast",
    "luminance",
    "palette_rgbs",
    "rgb",
    "rgba",
]
