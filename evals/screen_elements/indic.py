"""Query-gated Indic OCR experiments. No production resolver or packaging change."""

from __future__ import annotations

import unicodedata

from wire import Box


def indic_query(query: str) -> bool:
    """Route only target names containing a Telugu or Devanagari letter or digit.

    The screen's locale, other visible text and English UI words do not opt in.
    This deliberately does not claim broad coverage of every non-Latin script.
    """
    return any(
        (0x0900 <= ord(ch) <= 0x097F or 0x0C00 <= ord(ch) <= 0x0C7F) and unicodedata.category(ch).startswith(("L", "N"))
        for ch in query
    )


def candidate_source(method: str, route: str) -> str:
    if method in {"contour-ocr", "indic-crop"} and route != "english":
        return "control-box"
    if method == "indic-fallback" and route == "indic-crop":
        return "control-box"
    return "glyph"


def miss_stage(role: str, target: Box, label: str, result: dict, hit: bool, overlap, inside) -> str:
    """Post-hoc scoring only. Truth has no route back to the worker."""
    from proposals import unicode_words

    if hit:
        return "hit"
    if role in {"icon", "shape"}:
        return "no-rendered-text"
    if result["candidate_source"] == "control-box":
        if not any(overlap(b, target) >= 0.5 for b in result["candidates"]):
            return "control-proposal-missing"
        nearby = [r["text"] for r in result["recognized"] if overlap(r["box"], target) >= 0.5]
        if not nearby:
            return "region-reading-empty"
    else:
        nearby = [r["text"] for r in result["recognized"] if inside(r["box"], target)]
        if not nearby:
            return "no-nearby-glyph-output"
    wanted = unicode_words(label)
    if any(unicode_words(name) == wanted for name in nearby):
        return "matching-after-exact-reading"
    return "reading-different-from-target"
