"""Popup row segmentation from vertical side evidence and horizontal ink bands."""

from __future__ import annotations

import numpy as np

from wire import Box


def groups(indices, gap: int):
    if not len(indices):
        return []
    return np.split(indices, np.flatnonzero(np.diff(indices) > gap) + 1)


def popup_sides(rgb) -> list[Box]:
    """Identify paired, persistent vertical window edges; no contour tracing."""
    h, w, _ = rgb.shape
    edges = np.max(np.abs(np.diff(rgb, axis=1)), axis=2)
    runs = []
    for x in range(8, w - 9):
        for seq in groups(np.flatnonzero(edges[:, x] >= 10), 4):
            if len(seq) < 60:
                continue
            top, bot = int(seq[0]), int(seq[-1] + 1)
            if 75 <= bot - top <= h * 0.82 and len(seq) / (bot - top) >= 0.72:
                runs.append((x + 1, top, bot))
    boxes = []
    for left, top, bot in runs:
        for right, t2, b2 in runs:
            if max(84, w * 0.12) <= right - left <= w * 0.88 and abs(top - t2) <= 8 and abs(bot - b2) <= 8:
                boxes.append((left, min(top, t2), right, max(bot, b2)))
    kept = []
    for b in sorted(boxes, key=lambda b: -(b[3] - b[1]) * (b[2] - b[0])):
        if not any(all(abs(x - y) <= 9 for x, y in zip(b, old)) for old in kept):
            kept.append(b)
    return kept


def row_bands(image) -> tuple[list[Box], list[Box]]:
    rgb = np.asarray(image, dtype=np.int16)
    boxes = []
    text_crops = []
    for left, top, right, bot in popup_sides(rgb):
        width = right - left
        # The label is left aligned after the icon column. Suppress the shortcut
        # column and window borders; only text ink should vote for a new row.
        text_left = left + max(8, round(width * 0.10))
        text_right = left + round(width * 0.73)
        cut = rgb[top:bot, text_left:text_right, :]
        base = np.median(cut, axis=1, keepdims=True)
        ink = np.max(np.abs(cut - base), axis=2) >= 24
        density = ink.mean(axis=1)
        supported = np.flatnonzero((density >= 0.018) & (density < 0.64))
        centers = [(int(s[0]) + int(s[-1])) / 2 for s in groups(supported, 4) if 4 <= len(s) <= 32]
        if not 3 <= len(centers) <= 16:
            continue
        spacing = np.diff(centers)
        pitch = float(np.median(spacing))
        if pitch < 13 or max(spacing) > pitch * 1.8 or min(spacing) < pitch * 0.45:
            continue
        boundaries = [top, *[top + round((a + b) / 2) for a, b in zip(centers, centers[1:])], bot]
        for start, end in zip(boundaries, boundaries[1:]):
            if end - start < 10:
                continue
            boxes.append((left, start, right, end))
            text_crops.append((text_left, start, text_right, end))
    return boxes, text_crops


def menu_bar(image) -> tuple[list[Box], list[Box]]:
    """Find top horizontal strips and project glyph ink along the orthogonal axis."""
    rgb = np.asarray(image, dtype=np.int16)
    h, w, _ = rgb.shape
    max_y = min(90, round(h * 0.2))
    edges = np.max(np.abs(np.diff(rgb[:max_y], axis=0)), axis=2)
    separators = [0, *[int(np.median(g)) + 1 for g in groups(np.flatnonzero((edges >= 8).mean(axis=1) >= 0.62), 2)]]
    ranked = []
    for i, top in enumerate(separators):
        for bottom in separators[i + 1 :]:
            if not (16 <= bottom - top <= 33):
                continue
            strip = rgb[top + 3 : bottom - 3, :, :]
            delta = np.max(np.abs(strip - np.median(strip, axis=1, keepdims=True)), axis=2) >= 26
            delta[(delta.mean(axis=1) > 0.3)] = False
            points = np.flatnonzero(delta.sum(axis=0) >= 2)
            words = [g for g in groups(points, 6) if 6 <= g[-1] - g[0] <= 96]
            if not 4 <= len(words) <= 10 or words[0][0] > 33 or words[-1][-1] > w * 0.84:
                continue
            lefts = [max(0, int(words[0][0]) - 8), *[(int(a[-1]) + int(b[0])) // 2 for a, b in zip(words, words[1:])]]
            ends = [*lefts[1:], min(w, int(words[-1][-1]) + 9)]
            bounds = [(left, top, right, bottom) for left, right in zip(lefts, ends)]
            crops = [(max(0, int(g[0]) - 3), top + 2, min(w, int(g[-1]) + 4), bottom - 2) for g in words]
            ranked.append((len(words), -abs(bottom - top - 25), top, bounds, crops))
    if not ranked:
        return [], []
    *_, boxes, crops = max(ranked, key=lambda entry: entry[:3])
    return boxes, crops


def read_each_band(image, boxes, crops, ocr):
    """One PSM 7 call per band, then express its name with the band geometry."""
    import io

    from PIL import Image, ImageOps, ImageStat

    rows = []
    for bounds, crop in zip(boxes, crops):
        tile = image.crop(crop).convert("L")
        if ImageStat.Stat(tile).median[0] < 127:
            tile = ImageOps.invert(tile)
        tile = tile.resize((tile.width * 2, tile.height * 2), Image.Resampling.LANCZOS)
        tile = ImageOps.expand(tile, border=12, fill=255)
        out = io.BytesIO()
        tile.save(out, "PNG")
        try:
            found = ocr.read_frame(out.getvalue(), lang="eng", psm=7, upscale=1)
        except ocr.OcrUnavailable:
            continue
        title = " ".join(el.name for el in found if el.name)
        if title:
            x1, y1, x2, y2 = bounds
            rows.append({"title": title, "role": "AXStaticText", "x": x1, "y": y1, "w": x2 - x1, "h": y2 - y1})
    return rows
