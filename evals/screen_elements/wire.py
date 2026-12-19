"""Strict, metadata-free request/response types shared by the scorer and worker."""

from __future__ import annotations

import base64
import io
import math

from PIL import Image

MAX_PIXELS = 8_294_400
METHODS = (
    "abstain",
    "center",
    "ocr",
    "ocr-unicode",
    "contour-ocr",
    "tinyclip",
    "goclick",
    "ocr-refine",
    "menu-bands",
    "menu-match",
    "ocr-en-unicode",
    "indic-crop",
    "indic-crop-safe",
    "indic-fallback",
)
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
Box = tuple[int, int, int, int]


def frame_packet(image: Image.Image) -> dict[str, str]:
    # Copy only decoded RGB pixels. Not even PNG comments, ICC, EXIF or file names
    # survive this boundary. The worker's allowed frame input is just this buffer.
    rgb = image.convert("RGB")
    plain = Image.frombytes("RGB", rgb.size, rgb.tobytes())
    out = io.BytesIO()
    plain.save(out, "PNG", compress_level=1)
    return {"image": base64.b64encode(out.getvalue()).decode("ascii")}


def decode_frame(packet: dict) -> tuple[bytes, Image.Image]:
    if set(packet) != {"image"} or not isinstance(packet["image"], str):
        raise ValueError("detector frame input must contain only encoded raster pixels")
    data = base64.b64decode(packet["image"], validate=True)
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError("expected a normalized PNG raster")
    with Image.open(io.BytesIO(data), formats=("PNG",)) as im:
        if im.mode != "RGB" or getattr(im, "n_frames", 1) != 1 or im.info or im.width * im.height > MAX_PIXELS:
            raise ValueError("detector frame must be single RGB raster without metadata")
        return data, im.copy()


def decode_query(packet: dict) -> str:
    if set(packet) != {"query"}:
        raise ValueError("detector query input must contain only one query")
    query = packet["query"]
    if not isinstance(query, str) or not query.strip() or len(query) > 240:
        raise ValueError("invalid query string")
    return query


def box(value, size: tuple[int, int]) -> Box:
    if not isinstance(value, (tuple, list)) or len(value) != 4 or any(type(v) is not int for v in value):
        raise ValueError(f"invalid pixel box {value!r}")
    x1, y1, x2, y2 = value
    if not (0 <= x1 < x2 <= size[0] and 0 <= y1 < y2 <= size[1]):
        raise ValueError(f"pixel box out of frame {value!r}")
    return x1, y1, x2, y2


def milliseconds(value) -> float:
    if type(value) not in (float, int) or not math.isfinite(value) or value < 0:
        raise ValueError("invalid timing")
    return float(value)


def validate_result(record: dict, size: tuple[int, int]) -> dict:
    required = {"candidates", "selected", "match_ms", "match_cpu_ms"}
    allowed = required | {"decode_score", "route", "candidate_source", "recognized", "cold_query_ms", "guard_reason"}
    if not required <= record.keys() <= allowed:
        raise ValueError("invalid detector result envelope")
    confidence = record.get("decode_score")
    if confidence is not None and (
        type(confidence) not in (float, int) or not math.isfinite(confidence) or not 0 <= confidence <= 1
    ):
        raise ValueError("invalid raw decoding score")
    choices = [box(c, size) for c in record["candidates"]]
    selected = None if record["selected"] is None else box(record["selected"], size)
    if selected is not None and selected not in choices:
        raise ValueError("detector selected an unreported candidate")
    recognized = []
    for row in record.get("recognized", []):
        if set(row) != {"box", "text"} or not isinstance(row["text"], str) or len(row["text"]) > 240:
            raise ValueError("invalid recognized OCR record")
        rectangle = box(row["box"], size)
        if rectangle not in choices:
            raise ValueError("recognized text attached to an unreported box")
        recognized.append({"box": rectangle, "text": row["text"]})
    source = record.get("candidate_source")
    if source not in (None, "glyph", "control-box"):
        raise ValueError("unknown candidate source")
    route = record.get("route")
    if route not in (None, "english", "indic-primary", "indic-crop"):
        raise ValueError("unknown OCR route")
    cold = record.get("cold_query_ms")
    guard = record.get("guard_reason")
    if guard not in (None, "contrast", "visual-duplicate", "no-match", "passed"):
        raise ValueError("unknown guard result")
    return {
        "guard_reason": guard,
        "route": route,
        "candidate_source": source,
        "recognized": recognized,
        "cold_query_ms": None if cold is None else milliseconds(cold),
        "candidates": choices,
        "selected": selected,
        "match_ms": milliseconds(record["match_ms"]),
        "match_cpu_ms": None if record["match_cpu_ms"] is None else milliseconds(record["match_cpu_ms"]),
        "decode_score": confidence,
    }
