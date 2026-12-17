"""Record dexter's frame path - decode and encode - before its rewrite."""

import hashlib
import json
import pathlib
import sys
from types import SimpleNamespace

sys.path.insert(0, "src")

from PIL import Image

from drishti.engine.point.dexter import DexterPointer
from drishti.engine.point.wire import Rect

cases = {"encode": [], "source": []}


def pointer(**kwargs) -> DexterPointer:
    return DexterPointer("ws://127.0.0.1:8765/ws", **kwargs)


def image(width: int, height: int, colour) -> Image.Image:
    img = Image.new("RGB", (width, height), colour)
    for x in range(0, width, 7):
        for y in range(0, height, 5):
            img.putpixel((x, y), (255, 0, 0) if (x + y) % 2 else (0, 0, 255))
    return img


for size, colour in (((40, 30), (10, 20, 30)), ((64, 64), (200, 200, 200)), ((120, 20), (0, 0, 0))):
    img = image(*size, colour)
    for capture in (Rect(x=0, y=0, w=size[0], h=size[1]), Rect(x=4, y=2, w=size[0] - 8, h=size[1] - 4)):
        for cursor in (None, (10, 10), (0, 0), (size[0] - 1, size[1] - 1)):
            data = pointer()._encode(img, capture, cursor)
            cases["encode"].append(
                {
                    "image": [size[0], size[1], list(colour)],
                    "capture": [capture.x, capture.y, capture.w, capture.h],
                    "cursor": list(cursor) if cursor else None,
                    "bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            )

# draw_cursor off: the same frame with no cursor drawn
img = image(40, 30, (10, 20, 30))
data = pointer(draw_cursor=False)._encode(img, Rect(x=0, y=0, w=40, h=30), (10, 10))
cases["encode"].append(
    {
        "image": [40, 30, [10, 20, 30]],
        "capture": [0, 0, 40, 30],
        "cursor": [10, 10],
        "draw_cursor": False,
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
)

# _source: a ring frame decoded, with and without a guard that sees the bytes.
frame_bytes = Image.new("RGB", (16, 8), (5, 6, 7)).tobytes()
img = Image.new("RGB", (16, 8), (5, 6, 7))
buf = __import__("io").BytesIO()
img.save(buf, "JPEG", quality=50)
jpeg = buf.getvalue()
seen = []
frame = SimpleNamespace(jpeg=jpeg)
out = pointer(guard=seen.append)._source(frame)
cases["source"] = [
    {
        "guard_saw": [len(item) for item in seen],
        "size": list(out.size),
        "mode": out.mode,
        "corner": list(out.getpixel((0, 0))),
    }
]
plain = pointer()._source(frame)
cases["source"].append(
    {"guard_saw": [], "size": list(plain.size), "mode": plain.mode, "corner": list(plain.getpixel((0, 0)))}
)

pathlib.Path("tests/corpus/dexter_frames.json").write_text(json.dumps(cases, indent=0))
print("encode cases:", len(cases["encode"]), "source cases:", len(cases["source"]))
