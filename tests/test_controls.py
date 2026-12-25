"""Pause and Revoke All: two standing answers, neither of them the stop key.

Stop stops the run that is happening. Pause refuses the next one and survives a
restart; Revoke All un-pairs every phone and drops the client's drive consent.
These tests hold down the difference, because a control that quietly does the
other one's job is worse than no control at all.
"""

from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request

import pytest

from drishti.controls import Controls, ControlFile
from drishti.phone import bridge, control


def test_a_box_that_was_never_paused_is_not_paused(tmp_path):
    state = ControlFile(tmp_path / "controls.json").read()
    assert state == Controls()
    assert state.sentence == ""


def test_pause_survives_a_restart(tmp_path):
    path = tmp_path / "controls.json"
    first = ControlFile(path)
    first.pause(reason="eating")
    # A new process, reading the same file: that is what "survives a restart" means.
    second = ControlFile(path)
    state = second.read()
    assert state.paused is True
    assert state.reason == "eating"
    assert "paused at the PC" in state.sentence and "eating" in state.sentence
    assert second.refuse("run_task") == state.sentence


def test_resume_clears_the_pause_and_the_reason(tmp_path):
    path = tmp_path / "controls.json"
    controls = ControlFile(path)
    controls.pause(reason="eating")
    state = controls.resume()
    assert state.paused is False and state.reason == ""
    assert ControlFile(path).refuse("run_task") is None


def test_pause_refuses_work_and_nothing_else(tmp_path):
    controls = ControlFile(tmp_path / "controls.json")
    controls.pause()
    for op in ("run_task", "act", "decide"):
        assert controls.refuse(op), op
    for op in ("observe", "tasks", "stop", "pause", "resume", "controls"):
        assert controls.refuse(op) is None, f"{op} must still work while paused"


def test_revoke_all_raises_the_generation_and_leaves_the_pause_alone(tmp_path):
    path = tmp_path / "controls.json"
    controls = ControlFile(path)
    controls.pause(reason="eating")
    state = controls.revoke()
    assert state.generation == 1
    assert state.revoked_at is not None
    assert state.paused is True, "revoking phones is not the same answer as resuming work"

    again = ControlFile(path)
    assert again.read().generation == 1, "the generation has to outlive the process"
    assert again.revoke().generation == 2


def test_the_file_is_written_atomically(tmp_path):
    path = tmp_path / "controls.json"
    ControlFile(path).pause()
    assert json.loads(path.read_text(encoding="utf-8"))["paused"] is True
    assert list(tmp_path.glob("*.tmp")) == [], "a half-written control file must not be left behind"


def test_a_damaged_file_is_not_a_pause_and_not_a_crash(tmp_path):
    path = tmp_path / "controls.json"
    path.write_text("{not json", encoding="utf-8")
    assert ControlFile(path).read() == Controls()


# --------------------------------------------------------------- the session
def session_at(tmp_path):
    from drishti.config import Config
    from drishti.server.session import Session

    class Socket:
        def __init__(self) -> None:
            self.sent: list[dict] = []

        async def send(self, payload):
            self.sent.append(json.loads(payload))

    cfg = Config(data_dir=str(tmp_path))
    controls = ControlFile(tmp_path / "controls.json")
    return Session(cfg, Socket(), controls=controls), controls


def test_a_paused_session_refuses_a_task_and_says_why(tmp_path):
    session, _controls = session_at(tmp_path)

    async def run():
        await session.call("pause", reason="from the phone")
        assert (await session.call("controls"))["paused"] is True
        with pytest.raises(ValueError) as caught:
            await session.call("run_task", text="open notepad")
        assert "paused at the PC" in str(caught.value)
        assert "from the phone" in str(caught.value)
        await session.call("resume")
        assert (await session.call("controls"))["paused"] is False
        session.tasks.close()

    asyncio.run(run())


def test_a_spoken_or_typed_task_is_refused_too_not_only_the_control_channel(tmp_path):
    """The voice, the typed box and a re-activated task arrive without `call`."""
    session, _controls = session_at(tmp_path)

    async def run():
        await session.call("pause", reason="eating")
        with pytest.raises(ValueError) as caught:
            await session.start("open notepad", user=True)
        assert "paused at the PC" in str(caught.value)
        session.tasks.close()

    asyncio.run(run())


def test_revoke_all_drops_the_drive_consent_and_returns_to_dry_run(tmp_path):
    session, _controls = session_at(tmp_path)
    session.consent = True
    session.mode = "drive"

    async def run():
        answer = await session.call("revoke_all")
        assert answer["revoked"] is True and answer["consent"] is False
        assert session.consent is False
        assert session.mode == "dry-run"
        assert (await session.call("controls"))["generation"] == 1
        session.tasks.close()

    asyncio.run(run())


# ------------------------------------------------------------------ the phone
@pytest.fixture()
def phone(monkeypatch, tmp_path):
    seen: dict = {"paused": False, "generation": 0, "ops": []}

    def fake_call(self, op, **args):
        seen["ops"].append((op, args))
        if op == "observe":
            return {
                "label": "Working",
                "mode": "background",
                "seq": 1,
                "jpeg": "aGk=",
                "tasks": [],
                "paused": seen["paused"],
            }
        if op == "pause":
            seen["paused"] = True
            return {"paused": True}
        if op == "resume":
            seen["paused"] = False
            return {"paused": False}
        if op == "revoke_all":
            seen["generation"] += 1
            return {"revoked": True, "generation": seen["generation"], "consent": False}
        if op == "run_task":
            if seen["paused"]:
                raise control.ControlError("paused at the PC: nothing new will start until it is resumed")
            return {"task_id": 2}
        return {}

    monkeypatch.setattr(bridge.Bridge, "call", fake_call)
    httpd, pairing = bridge.start(brain_port=8765, host="127.0.0.1", port=0, code="481920")
    port = httpd.server_address[1]
    try:
        yield port, pairing, seen
    finally:
        httpd.shutdown()
        httpd.server_close()


def request(port: int, path: str, *, body=None, cookie: str | None = None, headers: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=data, method="POST" if data is not None else "GET"
    )
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    if cookie:
        req.add_header("Cookie", cookie)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()


def pair(port: int) -> str:
    _s, headers, body = request(port, "/api/ask", body={})
    code = json.loads(body)["code"]
    request(port, "/api/consent", body={"code": code}, headers={"Origin": f"http://127.0.0.1:{port}"})
    _s, headers, body = request(port, "/api/ask", body={}, cookie=headers["Set-Cookie"])
    return headers["Set-Cookie"].split(";")[0]


def test_the_phone_can_pause_and_the_state_says_so(phone):
    port, _pairing, seen = phone
    cookie = pair(port)
    status, _h, body = request(port, "/api/pause", body={}, cookie=cookie)
    assert status == 200 and json.loads(body)["paused"] is True
    assert seen["paused"] is True

    _s, _h, body = request(port, "/api/state", cookie=cookie)
    assert json.loads(body)["paused"] is True

    _s, _h, body = request(port, "/api/say", body={"text": "open notepad"}, cookie=cookie)
    answer = json.loads(body)
    assert answer["accepted"] is False and "paused" in answer["error"]

    _s, _h, body = request(port, "/api/resume", body={}, cookie=cookie)
    assert json.loads(body)["paused"] is False
    assert seen["paused"] is False


def test_revoke_all_on_the_phone_unpairs_the_phone(phone):
    port, pairing, seen = phone
    cookie = pair(port)
    assert request(port, "/api/state", cookie=cookie)[0] == 200

    status, _h, body = request(port, "/api/revoke", body={}, cookie=cookie)
    assert status == 200
    assert json.loads(body)["revoked"] is True
    assert seen["generation"] == 1
    assert pairing.paired is False
    assert request(port, "/api/state", cookie=cookie)[0] == 401, "the phone in your hand stops being a way in"

    _status, _headers, fresh = request(port, "/api/ask", body={})
    assert json.loads(fresh)["state"] == "waiting"


def test_stop_pause_and_revoke_are_three_different_requests(phone):
    port, _pairing, seen = phone
    cookie = pair(port)
    request(port, "/api/stop", body={}, cookie=cookie)
    request(port, "/api/pause", body={}, cookie=cookie)
    request(port, "/api/revoke", body={}, cookie=cookie)
    ops = [op for op, _args in seen["ops"]]
    assert ops.count("stop") == 1 and ops.count("pause") == 1 and ops.count("revoke_all") == 1


def test_the_page_has_the_two_controls_and_no_fourth_stop():
    from drishti.phone.page import PAGE

    for needed in ('id="stop"', 'id="pause"', 'id="revoke"', "/api/pause", "/api/resume", "/api/revoke"):
        assert needed in PAGE, needed


def test_revoke_reaches_every_connected_session(tmp_path):
    """The phone talks to one session; revoking has to drop the consent on all of them."""
    from drishti.config import Config
    from drishti.server import Hub

    class Stub:
        def __init__(self) -> None:
            self.consent = True
            self.mode = "drive"
            self.dropped = 0

        async def drop_consent(self) -> None:
            self.dropped += 1
            self.consent = False
            self.mode = "dry-run"

    hub = Hub(Config(data_dir=str(tmp_path)))
    first, second = Stub(), Stub()
    hub.sessions = {first, second}

    count = asyncio.run(hub.revoke_all())
    assert count == 2
    assert (first.dropped, second.dropped) == (1, 1)
    assert first.consent is False and second.consent is False
    assert first.mode == second.mode == "dry-run"


def test_a_session_that_belongs_to_a_hub_asks_the_hub_to_revoke(tmp_path):
    session, _controls = session_at(tmp_path)
    called: list[str] = []

    async def hook() -> None:
        called.append("hub")

    session.revoke_hook = hook

    async def run():
        answer = await session.call("revoke_all")
        assert answer["revoked"] is True
        session.tasks.close()

    asyncio.run(run())
    assert called == ["hub"], "the session must not revoke only itself when it has a hub"


def test_a_post_with_a_body_leaves_the_connection_usable(phone):
    """A POST body the server never reads sits in the socket.

    This server speaks HTTP/1.1, so the next request on the same connection is parsed
    on top of those bytes, and a client that closes there gets the connection reset
    under it. On Windows that reset surfaced as
    `ConnectionAbortedError: [WinError 10053]` on POST /api/revoke, which read like a
    flaky test and was an unread request body.
    """
    import http.client

    port, _pairing, _seen = phone
    cookie = pair(port)
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request(
            "POST", "/api/stop", body=b"{}", headers={"Content-Type": "application/json", "Cookie": cookie}
        )
        first = conn.getresponse()
        first.read()
        assert first.status == 200
        conn.request("GET", "/api/state", headers={"Cookie": cookie})
        second = conn.getresponse()
        body = second.read()
        assert second.status == 200, body
    finally:
        conn.close()
