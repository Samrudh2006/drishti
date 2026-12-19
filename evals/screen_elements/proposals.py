"""CPU pixels-only control proposals and a conservative OCR control-box matcher."""

from __future__ import annotations

import unicodedata

from wire import Box


def unicode_words(text: str) -> list[str]:
    """Mirror the standalone resolver Unicode fix (no runtime dependency on it)."""
    chunks = []
    word = ""
    for char in unicodedata.normalize("NFC", text.casefold()):
        if char.isalnum() or (word and unicodedata.category(char).startswith("M")):
            word += char
        elif word:
            chunks.append(word)
            word = ""
    if word:
        chunks.append(word)
    return [w[:-1] if w.isascii() and len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in chunks]


def area(a: Box) -> int:
    return (a[2] - a[0]) * (a[3] - a[1])


def overlap(a: Box, b: Box) -> int:
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def proposals(image) -> list[Box]:
    import cv2
    import numpy as np

    cv2.setNumThreads(1)
    gray = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (3, 3), 0), 22, 62)
    # Close very small breaks in rounded outlines without joining controls across gaps.
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((3, 3), dtype=np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    w, h = image.size
    for contour in contours:
        x, y, width, height = cv2.boundingRect(contour)
        if not (width >= 23 and height >= 16 and 0.45 <= width / height <= 22 and width * height <= w * h / 4):
            continue
        if cv2.contourArea(contour) < width * height * 0.4:
            continue
        candidates.append((x, y, x + width, y + height))
    boxes = []
    for proposed in sorted(candidates, key=lambda b: (-area(b), b[1], b[0])):
        if any(overlap(proposed, other) / min(area(proposed), area(other)) >= 0.9 for other in boxes):
            continue
        boxes.append(proposed)
        if len(boxes) >= 32:
            break
    return boxes


def region_rows(image, boxes: list[Box], ocr, language: str) -> list[dict]:
    """Batch the interiors of pixel-proposed control boxes into one OCR pass."""
    import io

    from PIL import Image, ImageOps, ImageStat

    if not boxes:
        return []
    band = 74
    sheet = Image.new("L", (850, band * len(boxes)), 255)
    for i, (x1, y1, x2, y2) in enumerate(boxes):
        inset = min(6, max(2, (y2 - y1) // 10))
        tile = image.crop((x1 + inset, y1 + inset, x2 - inset, y2 - inset)).convert("L")
        if ImageStat.Stat(tile).median[0] < 127:
            tile = ImageOps.invert(tile)
        scale = min(2.2, 800 / tile.width, 52 / tile.height)
        tile = tile.resize(
            (max(1, round(tile.width * scale)), max(1, round(tile.height * scale))), Image.Resampling.LANCZOS
        )
        sheet.paste(tile, ((sheet.width - tile.width) // 2, i * band + (band - tile.height) // 2))
    buf = io.BytesIO()
    sheet.save(buf, "PNG")
    try:
        found = ocr.read_frame(buf.getvalue(), lang=language, psm=6, upscale=1)
    except ocr.OcrUnavailable:
        return []
    grouped = {}
    for element in found:
        rect = element.rect
        if rect is not None and element.name:
            idx = int((rect.y + rect.height / 2) // band)
            if 0 <= idx < len(boxes):
                grouped.setdefault(idx, []).append(element.name)
    return [{"box": boxes[i], "title": " ".join(names)} for i, names in grouped.items()]


def crop_choice(query: str, rows: list[dict], boxes: list[Box]) -> Box | None:
    words = unicode_words(query)
    if not words:
        return None
    ords = {"first": 0, "second": 1, "last": -1, "left": 0, "right": -1, "ఎడమ": 0, "కుడి": -1, "बायाँ": 0, "दायाँ": -1}
    ordinal = ords.get(words[0]) if len(words) > 1 else None
    if ordinal is not None:
        words = words[1:]
    hits = set()
    for row in rows:
        if unicode_words(row["title"]) != words:
            continue
        if row["box"] not in boxes:
            raise ValueError("OCR region escaped proposals")
        hits.add(row["box"])
    if ordinal is not None and len(hits) > 1:
        ordered = sorted(hits, key=lambda b: (b[1] // 12, b[0]))
        return ordered[ordinal] if ordinal < len(ordered) else None
    return next(iter(hits)) if len(hits) == 1 else None


def refine_glyph(image, glyph: Box) -> Box | None:
    """Re-use the existing contour proposer within a fixed, pixels-only glyph ROI."""
    x1, y1, x2, y2 = glyph
    mx = max(48, x2 - x1)
    my = max(30, y2 - y1)
    roi = (max(0, x1 - mx), max(0, y1 - my), min(image.width, x2 + mx), min(image.height, y2 + my))
    patch = image.crop(roi)
    viable = []
    for b in proposals(patch):
        if b[0] <= 1 or b[1] <= 1 or b[2] >= patch.width - 1 or b[3] >= patch.height - 1:
            continue  # The outline must be entirely visible inside this ROI.
        g = (b[0] + roi[0], b[1] + roi[1], b[2] + roi[0], b[3] + roi[1])
        if overlap(g, glyph) >= area(glyph) * 0.95 and area(g) >= area(glyph) * 1.4:
            viable.append(g)
    return viable[0] if len(viable) == 1 else None
