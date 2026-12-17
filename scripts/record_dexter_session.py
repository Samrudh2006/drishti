"""Record dexter's session loop against a scripted server, before its rewrite."""

import asyncio
import json
import pathlib
import sys
from io import BytesIO
from types import SimpleNamespace

sys.path.insert(0, "src")

from PIL import Image

from drishti.engine.point import dexter
from drishti.engine.point.wire import Actions, Rect


class FakeWS:
    def __init__(self, script):
        self.script = list(script)
        self.sent = []
        self.closed = 0

    async def send(self, data):
        self.sent.append(data)

    async def recv(self):
        if not self.script:
            raise TimeoutError("the script ran out")
        return self.script.pop(0)

    async def close(self):
        self.closed += 1


def frame(width=64, height=48):
    buf = BytesIO()
    Image.new("RGB", (width, height), (200, 200, 200)).save(buf, "JPEG")
    return SimpleNamespace(jpeg=buf.getvalue(), width=width, height=height, seq=1)


def ring(payload):
    return SimpleNamespace(newest=lambda: payload)


def config(**overrides):
    base = dict(
        control_hz=5,
        request_stride=2,
        images_per_request=1,
        image_stride=1,
        image_on_every_capture=True,
        button_threshold=0.5,
        cursor_deadzone=0.05,
        scroll_threshold=0.5,
        scroll_gain=1.0,
        combine="play_steps",
        model="dexter-small",
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def pointer(ws, **kwargs):
    async def connect(_url):
        return ws

    return dexter.DexterPointer("ws://127.0.0.1:8770/ws", connect=connect, **kwargs)


def actions(status, rows=(), session=None, first=10, read=10):
    return Actions(
        session_id=session or SID, rows=tuple(rows), first_frame_id=first, read_frame_id=read, inference_ms=1.5, step_status=status
    )


HANDSHAKE = [
    ("server_config", config()),
    ("view_set", Rect(0, 0, 64, 48)),
    ("warmup_done", True),
    ("session_ready", True),
]


def run(ws, instruction="click Apply", dispatch=None, **kwargs):
    async def ok(_line):
        return True

    async def no(_line):
        return False

    return asyncio.run(
        pointer(ws, **kwargs).point(instruction, frames=ring(frame()), dispatch=dispatch or ok)
    )


cases = []
dexter.wire.decode = lambda raw: raw  # the script is already (kind, value)
# A fixed session id, so the scripted server can answer for the session the client made.
dexter.uuid = SimpleNamespace(uuid4=lambda: SimpleNamespace(hex="0123456789abcdef0123456789abcdef"))
SID = "ff_" + "0123456789abcdef0123"

scenarios = [
    ("complete", HANDSHAKE + [("actions", actions("complete"))]),
    ("impossible", HANDSHAKE + [("actions", actions("impossible"))]),
    ("other_session", HANDSHAKE + [("actions", actions("complete", session="ff_other"))]),
    ("unexpected", HANDSHAKE + [("server_config", config())]),
]
for name, script in scenarios:
    ws = FakeWS(script)
    result = run(ws)
    cases.append(
        {
            "name": name,
            "status": result.status,
            "detail": result.detail,
            "steps": result.steps,
            "lines": result.lines,
            "sent": len(ws.sent),
            "closed": ws.closed,
            "capture": [result.capture.x, result.capture.y, result.capture.w, result.capture.h] if result.capture else None,
        }
    )

ws = FakeWS(list(scenarios[0][1]))
result = run(ws, dispatch=lambda line: False if asyncio.iscoroutinefunction(line) is False else False)
cases.append(
    {
        "name": "dispatch_refused",
        "status": result.status,
        "detail": result.detail,
        "steps": result.steps,
        "lines": result.lines,
        "sent": len(ws.sent),
        "closed": ws.closed,
        "capture": [result.capture.x, result.capture.y, result.capture.w, result.capture.h] if result.capture else None,
    }
)

pathlib.Path("tests/corpus/dexter_session.json").write_text(json.dumps(cases, indent=0, default=str))
print("cases:", [(c["name"], c["status"], c["steps"]) for c in cases])
