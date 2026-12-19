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
    if method in {"contour-ocr", "indic-crop", "indic-crop-safe"} and route != "english":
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


def luminance_contrast(image, box: Box):
    """Contrast against the median interior luminance, not a widget state flag."""
    import numpy as np

    x1, y1, x2, y2 = box
    inset = min(7, (x2 - x1) // 4, (y2 - y1) // 4)
    if inset < 2:
        return None
    rgb = np.asarray(image.crop((x1 + inset, y1 + inset, x2 - inset, y2 - inset)), dtype=np.float64) / 255
    linear = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    lum = linear @ np.asarray((0.2126, 0.7152, 0.0722))
    bg = np.median(lum)
    return (np.maximum(lum, bg) + 0.05) / (np.minimum(lum, bg) + 0.05)


def label_signature(values):
    """Shape of high-contrast interior ink; independent of OCR text output."""
    import numpy as np
    from PIL import Image

    if values is None:
        return None
    mask = values >= 2.0
    yy, xx = np.nonzero(mask)
    if len(xx) < 25 or np.mean(mask) > 0.45:
        return None
    trim = mask[min(yy) : max(yy) + 1, min(xx) : max(xx) + 1]
    h, w = trim.shape
    if h < 5 or w < 8:
        return None
    bitmap = np.asarray(Image.fromarray(trim).resize((96, 32), Image.Resampling.NEAREST), dtype=bool)
    return (w, h, bitmap)


def guarded_pick(image, query, picked, boxes) -> tuple[Box | None, str]:
    """A conservative diagnostic gate. This is not enabled-state recognition."""
    import numpy as np

    from proposals import unicode_words

    if picked is None:
        return None, "no-match"
    contrast = luminance_contrast(image, picked)
    if contrast is None or contrast.size < 16:
        return None, "contrast"
    flat = contrast.ravel()
    # Training-family styles separate below 6.83 and above 10.85. Use 8.0,
    # deliberately refusing uncertain and normal low-contrast labels too.
    if float(np.mean(np.partition(flat, flat.size - 16)[-16:])) < 8.0:
        return None, "contrast"
    first = label_signature(contrast)
    if first is None:
        return None, "contrast"
    w, h, bitmap = first
    qualified = bool(
        unicode_words(query)[:1]
        and unicode_words(query)[0]
        in {
            "first",
            "second",
            "last",
            "left",
            "right",
            "ఎడమ",
            "కుడి",
            "बायाँ",
            "दायाँ",
        }
    )
    for box in boxes:
        if box == picked:
            continue
        other = label_signature(luminance_contrast(image, box))
        if other is None:
            continue
        x, y, mask = other
        if not (0.85 <= x / w <= 1.15 and 0.85 <= y / h <= 1.15):
            continue
        similarity = np.count_nonzero(bitmap & mask) / max(1, np.count_nonzero(bitmap | mask))
        if similarity >= 0.82 and not qualified:
            return None, "visual-duplicate"
        if similarity >= 0.82 and qualified:
            # Don't assume OCR chose the requested ordinal when only one copy was read.
            word = unicode_words(query)[0]
            ordinal = 0 if word in {"first", "left", "ఎడమ", "बायाँ"} else 1
            ordered = sorted((picked, box), key=lambda b: (b[1] // 12, b[0]))
            if ordered[ordinal] != picked:
                return None, "visual-duplicate"
    return picked, "passed"
