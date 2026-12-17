"""Dexter's frame path, replayed against what it produced before the rewrite.

Two methods carry every frame the pointer sends: `_source` decodes a ring frame after the
guard has seen its bytes, and `_encode` crops to the capture rect, draws the cursor
polygon when it is asked to, and writes a JPEG at the quality Dexter's own client uses.

tests/corpus/dexter_frames.json holds what they produced before the rewrite, recorded by
scripts/record_dexter_frames.py: 25 encodes over three images, two capture rects, four
cursor positions including the corner and none at all, plus one with the cursor drawing
turned off - each with its byte count and its SHA-256, because the bytes are the
behaviour here - and two decodes, one of them with a guard that has to see the frame.
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from drishti.engine.point.dexter import DexterPointer
from drishti.engine.point.wire import Rect

CORPUS = Path(__file__).with_name("corpus") / "dexter_frames.json"


def load() -> dict:
    return json.loads(CORPUS.read_text(encoding="utf-8"))


def pointer(**kwargs) -> DexterPointer:
    return DexterPointer("ws://127.0.0.1:8765/ws", **kwargs)


def image(width: int, height: int, colour) -> Image.Image:
    img = Image.new("RGB", (width, height), colour)
    for x in range(0, width, 7):
        for y in range(0, height, 5):
            img.putpixel((x, y), (255, 0, 0) if (x + y) % 2 else (0, 0, 255))
    return img


def test_the_corpus_is_the_size_it_says_it_is() -> None:
    data = load()
    assert (len(data["encode"]), len(data["source"])) == (25, 2)


def test_every_encode_produces_the_same_bytes() -> None:
    wrong = []
    for case in load()["encode"]:
        width, height, colour = case["image"]
        img = image(width, height, tuple(colour))
        capture = Rect(*case["capture"])
        cursor = tuple(case["cursor"]) if case["cursor"] else None
        encoder = pointer(draw_cursor=case.get("draw_cursor", True))
        data = encoder._encode(img, capture, cursor)
        got = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        if got != {"bytes": case["bytes"], "sha256": case["sha256"]}:
            wrong.append((case["image"], case["capture"], case["cursor"], got))
    assert not wrong, wrong[:2]


def test_every_decode_comes_back_the_same() -> None:
    img = Image.new("RGB", (16, 8), (5, 6, 7))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=50)
    frame = SimpleNamespace(jpeg=buf.getvalue())

    seen: list[bytes] = []
    out = pointer(guard=seen.append)._source(frame)
    got = {"guard_saw": [len(item) for item in seen], "size": list(out.size), "mode": out.mode, "corner": list(out.getpixel((0, 0)))}
    assert got == load()["source"][0]

    plain = pointer()._source(frame)
    got = {"guard_saw": [], "size": list(plain.size), "mode": plain.mode, "corner": list(plain.getpixel((0, 0)))}
    assert got == load()["source"][1]
