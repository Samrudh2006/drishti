"""The dexter lane's handshake, and every way it refuses to send a frame.

This lane turns words into mouse commands, so its refusals are what keeps a
wrong instruction from becoming a wrong click. Each test drives the real
`DexterPointer.point()` against a scripted server: the deciding code is the real
code, only the socket is a fake.
"""

from __future__ import annotations

import asyncio
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image

from drishti.engine.point import dexter
from drishti.engine.point.wire import Rect


class FakeWS:
    """A dexter-server that answers from a script and records what it was sent."""

    def __init__(self, script: list[tuple[str, object]]) -> None:
        self.script = list(script)
        self.sent: list[bytes] = []
        self.closed = 0

    async def send(self, data: bytes) -> None:
        self.sent.append(data)

    async def recv(self) -> object:
        if not self.script:
            raise TimeoutError("the script ran out")
        return self.script.pop(0)

    async def close(self) -> None:
        self.closed += 1


def frame(width: int = 64, height: int = 48) -> SimpleNamespace:
    buf = BytesIO()
    Image.new("RGB", (width, height), (200, 200, 200)).save(buf, "JPEG")
    return SimpleNamespace(jpeg=buf.getvalue(), width=width, height=height)


def ring(payload: object) -> SimpleNamespace:
    return SimpleNamespace(newest=lambda: payload)


def config(**overrides: object) -> SimpleNamespace:
    base = dict(
        control_hz=5, request_stride=2, images_per_request=1, image_stride=1,
        image_on_every_capture=True, button_threshold=0.5, cursor_deadzone=0.05,
        scroll_threshold=0.5, scroll_gain=1.0, combine="play_steps", model="dexter-small",
    )
    base.update(overrides)
    return SimpleNamespace(**base)


@pytest.fixture(autouse=True)
def plain_decode(monkeypatch: pytest.MonkeyPatch) -> None:
    """The script is already (kind, value): skip the msgpack layer, not the logic."""
    monkeypatch.setattr(dexter.wire, "decode", lambda raw: raw)


def pointer(ws: FakeWS | None = None, **kwargs: object) -> dexter.DexterPointer:
    async def connect(_url: str) -> FakeWS:
        assert ws is not None
        return ws

    return dexter.DexterPointer("ws://127.0.0.1:8770/ws", connect=connect, **kwargs)


async def dispatched(line: str) -> bool:
    return True


def run(pointer_: dexter.DexterPointer, instruction: str, frames: object) -> dexter.PointResult:
    return asyncio.run(pointer_.point(instruction, frames=frames, dispatch=dispatched))


def test_an_empty_instruction_never_reaches_the_network() -> None:
    result = run(pointer(FakeWS([])), "   ", ring(frame()))
    assert (result.status, result.detail) == ("error", "empty instruction")


def test_no_frame_means_no_session_and_says_so() -> None:
    result = run(pointer(FakeWS([])), "click Apply", ring(None))
    assert (result.status, result.detail) == ("error", "no frame")


def test_a_guard_that_refuses_a_frame_stops_it_before_it_leaves() -> None:
    def guard(_jpeg: bytes) -> None:
        raise RuntimeError("lit outside the guard box")

    result = run(pointer(FakeWS([]), guard=guard), "click Apply", ring(frame()))
    assert result.status == "error"
    assert result.detail.startswith("frame guard: lit outside the guard box")


def test_a_server_that_does_not_play_steps_is_refused_in_one_sentence() -> None:
    ws = FakeWS([("server_config", config(combine="single_step"))])
    result = run(pointer(ws), "click Apply", ring(frame()))
    assert result.status == "error"
    assert result.detail == "this dexter-server does not serve a step model"
    assert ws.closed == 1


def test_a_server_that_refuses_the_view_twice_is_refused_with_the_size() -> None:
    ws = FakeWS([
        ("server_config", config()),
        ("view_refused", "too big"),
        ("view_refused", "too big"),
    ])
    result = run(pointer(ws), "click Apply", ring(frame()))
    assert result.status == "error"
    assert "refused the 64x48 frame" in result.detail


def test_a_view_outside_the_frame_is_refused_rather_than_trusted() -> None:
    ws = FakeWS([("server_config", config()), ("view_set", Rect(0, 0, 4096, 4096))])
    result = run(pointer(ws), "click Apply", ring(frame()))
    assert result.status == "error"
    assert "outside the 64x48 frame" in result.detail


def test_an_unreachable_server_is_one_sentence_naming_the_address() -> None:
    async def refuse(_url: str) -> None:
        raise ConnectionRefusedError("nothing there")

    pointer_ = dexter.DexterPointer("ws://127.0.0.1:8770/ws", connect=refuse)
    result = run(pointer_, "click Apply", ring(frame()))
    assert result.status == "error"
    assert result.detail.startswith("cannot reach dexter-server at ws://127.0.0.1:8770/ws")
    assert "ConnectionRefusedError" in result.detail


def test_probe_reports_the_model_the_rate_and_the_handshake_time() -> None:
    ws = FakeWS([("server_config", config())])

    async def connect(_url: str) -> FakeWS:
        return ws

    line = asyncio.run(dexter.probe("ws://127.0.0.1:8770/ws", connect=connect))
    assert line.startswith("model dexter-small, 5 Hz, handshake ")
    assert ws.closed == 1


def test_probe_names_the_message_a_strange_server_sent() -> None:
    ws = FakeWS([("nonsense", {})])

    async def connect(_url: str) -> FakeWS:
        return ws

    with pytest.raises(dexter.PointerError) as caught:
        asyncio.run(dexter.probe("ws://127.0.0.1:8770/ws", connect=connect))
    assert "unexpected nonsense from dexter-server" in str(caught.value)


def test_probe_says_a_server_answered_but_not_as_a_dexter_server(monkeypatch: pytest.MonkeyPatch) -> None:
    """A socket that is not dexter at all: the reply cannot even be decoded."""
    ws = FakeWS([("server_config", config())])

    async def connect(_url: str) -> FakeWS:
        return ws

    def broken(raw: object) -> object:
        raise dexter.wire.WireError("not msgpack")

    monkeypatch.setattr(dexter.wire, "decode", broken)
    with pytest.raises(dexter.PointerError) as caught:
        asyncio.run(dexter.probe("ws://127.0.0.1:8770/ws", connect=connect))
    assert "answered but not as a dexter-server" in str(caught.value)


def test_a_url_carrying_a_password_is_refused_and_never_echoed() -> None:
    with pytest.raises(dexter.PointerError) as caught:
        dexter.check_url("ws://user:secret@10.0.0.5:8770/ws")
    assert "must not carry a user or password" in str(caught.value)
    assert "secret" not in str(caught.value)


def test_a_url_that_is_not_the_ws_path_is_refused() -> None:
    with pytest.raises(dexter.PointerError) as caught:
        dexter.check_url("ws://127.0.0.1:8770/api")
    assert "/ws path only" in str(caught.value)


def test_a_plain_http_url_is_refused_with_the_scheme_it_got() -> None:
    with pytest.raises(dexter.PointerError) as caught:
        dexter.check_url("http://127.0.0.1:8770/ws")
    assert "got scheme 'http'" in str(caught.value)
