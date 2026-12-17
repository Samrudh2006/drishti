"""Dexter's session loop, replayed against a scripted server.

`DexterPointer.point()` is the whole client: open, config, view, warmup, session, then the
sender and receiver that pace requests and dispatch the lines the server asks for. The
socket is the only thing faked here, as in tests/test_point_dexter_handshake.py - the
deciding code is real.

tests/corpus/dexter_session.json was recorded from the module as it stood, by
scripts/record_dexter_session.py: a session that completes in one step, one that comes
back impossible, one whose actions name another session, one that sends an unexpected
message mid-session, and one where the client refuses the line. Each case records the
status, the detail, the step count, the lines dispatched, how many messages were sent and
the capture rect.
"""

from __future__ import annotations

import asyncio
import json
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from drishti.engine.point import dexter
from drishti.engine.point.wire import Actions, Rect

CORPUS = Path(__file__).with_name("corpus") / "dexter_session.json"
SID = "ff_" + "0123456789abcdef0123"


class FakeWS:
    def __init__(self, script) -> None:
        self.script = list(script)
        self.sent: list[bytes] = []
        self.closed = 0

    async def send(self, data: bytes) -> None:
        self.sent.append(data)

    async def recv(self):
        if not self.script:
            raise TimeoutError("the script ran out")
        return self.script.pop(0)

    async def close(self) -> None:
        self.closed += 1


def frame(width: int = 64, height: int = 48) -> SimpleNamespace:
    buf = BytesIO()
    Image.new("RGB", (width, height), (200, 200, 200)).save(buf, "JPEG")
    return SimpleNamespace(jpeg=buf.getvalue(), width=width, height=height, seq=1)


def ring(payload: object) -> SimpleNamespace:
    return SimpleNamespace(newest=lambda: payload)


def config(**overrides: object) -> SimpleNamespace:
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


def actions(status: str, rows=(), session: str | None = None, first: int = 10, read: int = 10) -> Actions:
    return Actions(
        session_id=session or SID,
        rows=tuple(rows),
        first_frame_id=first,
        read_frame_id=read,
        inference_ms=1.5,
        step_status=status,
    )


HANDSHAKE = [
    ("server_config", config()),
    ("view_set", Rect(0, 0, 64, 48)),
    ("warmup_done", True),
    ("session_ready", True),
]

SCENARIOS = {
    "complete": HANDSHAKE + [("actions", actions("complete"))],
    "impossible": HANDSHAKE + [("actions", actions("impossible"))],
    "other_session": HANDSHAKE + [("actions", actions("complete", session="ff_other"))],
    "unexpected": HANDSHAKE + [("server_config", config())],
    "dispatch_refused": HANDSHAKE + [("actions", actions("complete"))],
}


def load() -> list[dict]:
    return json.loads(CORPUS.read_text(encoding="utf-8"))


def run(name: str) -> dict:
    async def connect(_url: str) -> FakeWS:
        return ws

    async def ok(_line: str) -> bool:
        return name != "dispatch_refused"

    ws = FakeWS(SCENARIOS[name])
    pointer = dexter.DexterPointer("ws://127.0.0.1:8770/ws", connect=connect)
    result = asyncio.run(pointer.point("click Apply", frames=ring(frame()), dispatch=ok))
    return {
        "name": name,
        "status": result.status,
        "detail": result.detail,
        "steps": result.steps,
        "lines": result.lines,
        "sent": len(ws.sent),
        "closed": ws.closed,
        "capture": [result.capture.x, result.capture.y, result.capture.w, result.capture.h] if result.capture else None,
    }


def test_the_corpus_is_the_size_it_says_it_is() -> None:
    assert [case["name"] for case in load()] == ["complete", "impossible", "other_session", "unexpected", "dispatch_refused"]


def test_every_session_comes_back_the_same(monkeypatch) -> None:
    monkeypatch.setattr(dexter.wire, "decode", lambda raw: raw)
    monkeypatch.setattr(
        dexter, "uuid", SimpleNamespace(uuid4=lambda: SimpleNamespace(hex="0123456789abcdef0123456789abcdef"))
    )
    wrong = []
    for case in load():
        got = run(case["name"])
        if got != case:
            wrong.append((case["name"], case, got))
    assert not wrong, wrong[0]
