"""Record dexter.py's pure answers before its rewrite."""

import json
import pathlib
import sys

sys.path.insert(0, "src")

from PIL import Image

from drishti.engine.point import dexter
from drishti.engine.point.wire import Actions, Rect

cases = {"check_url": [], "is_loopback": [], "cleartext_remote": [], "lit_bbox": [], "steps": [], "summary": []}

URLS = [
    "ws://127.0.0.1:8765/ws",
    "wss://dexter.example.com/ws",
    "ws://localhost:8765/ws",
    "ws://user:pass@127.0.0.1:8765/ws",
    "ws://user@127.0.0.1:8765/ws",
    "ws://127.0.0.1:8765/ws?key=secret",
    "ws://127.0.0.1:8765/ws#frag",
    "ws://127.0.0.1:8765/other",
    "http://127.0.0.1:8765/ws",
    "127.0.0.1:8765/ws",
    "",
    "not a url at all",
    "ws://127.0.0.1:8765",
    "ws:///ws",
    "wss://[::1]:8765/ws",
    "ws://127.0.0.1:8765/ws/extra",
]
for url in URLS:
    try:
        cases["check_url"].append({"url": url, "ok": dexter.check_url(url)})
    except dexter.PointerError as exc:
        cases["check_url"].append({"url": url, "error": str(exc)})

for host in ("localhost", "LOCALHOST", "127.0.0.1", "::1", "10.0.0.1", "example.com", "", None, "127.1.2.3"):
    cases["is_loopback"].append({"host": host, "loopback": dexter.is_loopback(host)})

for url in ("ws://127.0.0.1:8765/ws", "ws://example.com/ws", "wss://example.com/ws", "http://example.com/ws", "ws://localhost/ws"):
    cases["cleartext_remote"].append({"url": url, "cleartext": dexter.cleartext_remote(url)})

for name, pixels in [
    ("black", [(0, 0, 0)] * 4),
    ("white", [(255, 255, 255)] * 4),
    ("dot", [(0, 0, 0), (0, 0, 0), (255, 255, 255), (0, 0, 0)]),
    ("dim", [(20, 20, 20)] * 4),
]:
    img = Image.new("RGB", (2, 2))
    img.putdata(pixels)
    cases["lit_bbox"].append({"name": name, "bbox": dexter.lit_bbox(img)})

# The pacing: request, wait, take, and when the next request is due.
def actions(rows, first=10, read=10):
    return Actions(session_id="s", rows=tuple(rows), first_frame_id=first, read_frame_id=read, inference_ms=1.0, step_status=None)


steps = dexter._Steps(stride=4)
trace = []
for frame in (0, 1, 4, 8):
    trace.append({"frame": frame, "due": steps.due(frame)})
steps.requested(8)
trace.append({"frame": 8, "after_request": True, "due_8": steps.due(8), "due_11": steps.due(11), "due_12": steps.due(12)})
steps.take(actions([(0.0, 0.0, 0.0, 0.0, 0.0)] * 2), 12)
trace.append({"after_take": True, "due_12": steps.due(12), "due_13": steps.due(13), "due_14": steps.due(14),
              "request_after": steps.request_after, "steps_end": steps.steps_end, "rows": [list(r) for r in steps.rows]})
cases["steps"].append(trace)

# The press-twice path: a row with a press that repeats changes when the next request is due.
steps2 = dexter._Steps(stride=4)
steps2.take(actions([(1.0, 1.0, 1.0, 1.0, 1.0)] * 2, first=12, read=10), 0)
cases["steps"].append([{"after_take": True, "request_after": steps2.request_after, "steps_end": steps2.steps_end,
                        "due_0": steps2.due(0), "due_1": steps2.due(1), "due_2": steps2.due(2)}])

for kwargs in (
    {"status": "done"},
    {"status": "done", "detail": "clicked 2", "steps": 2, "step_ms": [120.0, 80.0, 200.0], "inference_ms": [30.0, 10.0], "setup_ms": 1500.0, "first_press_ms": 640.0},
    {"status": "timeout", "detail": "no frame", "steps": 0, "setup_ms": 250.0},
    {"status": "impossible", "step_ms": [], "inference_ms": [12.0]},
):
    cases["summary"].append({"kwargs": {k: v for k, v in kwargs.items()}, "summary": dexter.PointResult(**kwargs).summary()})

# _cursor_px over the capture rect
for state, rect in (((0.5, 0.5), Rect(x=0, y=0, w=100, h=200)), ((0.0, 0.0), Rect(x=10, y=20, w=50, h=60))):
    cases["cursor_px"] = cases.get("cursor_px", [])
    cases["cursor_px"].append({"state": list(state), "rect": [rect.x, rect.y, rect.w, rect.h],
                               "px": list(dexter._cursor_px(state, rect))})

pathlib.Path("tests/corpus/dexter_pure.json").write_text(json.dumps(cases, indent=0, default=str))
print("written", {k: len(v) for k, v in cases.items()})
