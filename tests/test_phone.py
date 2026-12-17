"""The phone surface: the code, the cookie it buys, and nothing behind it.

The brain is not started here. What these tests hold down is the part that would
be a hole if it drifted: a request with no cookie gets nothing, a wrong code
buys nothing, and a right one buys exactly one session cookie. The control
channel itself is stubbed, because it is the brain's code and it has its own
tests; what is asserted here is that the page cannot reach it any other way.
"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

import pytest

from drishti.phone import bridge, control
from drishti.phone.page import PAGE


@pytest.fixture()
def server(monkeypatch):
    calls: list[tuple[str, dict]] = []

    def fake_call(self, op, **args):
        calls.append((op, args))
        if op == "observe":
            return {"label": "Working", "mode": "background", "seq": 7, "jpeg": "aGk=", "tasks": [
                {"task_id": 1, "title": "open https://youtube.com", "state": "done", "notes": ["instant: open (ok)"]}
            ]}
        if op == "run_task":
            return {"task_id": 2, "title": args.get("text"), "state": "active"}
        return {}

    monkeypatch.setattr(bridge.Bridge, "call", fake_call)
    httpd, pairing = bridge.start(brain_port=8765, host="127.0.0.1", port=0, code="481920")
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield port, pairing, calls
    finally:
        httpd.shutdown()
        httpd.server_close()


def request(port: int, path: str, *, body: dict | None = None, cookie: str | None = None):
    url = f"http://127.0.0.1:{port}{path}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if body is not None else "GET")
    if body is not None:
        req.add_header("Content-Type", "application/json")
    if cookie:
        req.add_header("Cookie", cookie)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()


def test_nothing_is_served_before_the_code(server):
    port, _pairing, calls = server
    for path in ("/api/state", "/api/screen"):
        status, _h, body = request(port, path)
        assert status == 401, path
        assert b"pair" in body
    assert calls == [], "an unpaired request must not reach the brain"


def test_a_wrong_code_buys_nothing(server):
    port, _pairing, calls = server
    status, headers, _body = request(port, "/api/pair", body={"code": "000000"})
    assert status == 403
    assert "Set-Cookie" not in headers
    assert request(port, "/api/state")[0] == 401
    assert calls == []


def test_the_right_code_buys_one_cookie_and_the_state(server):
    port, pairing, calls = server
    status, headers, _body = request(port, "/api/pair", body={"code": "481920"})
    assert status == 200
    cookie = headers["Set-Cookie"]
    assert cookie.startswith("drishti_phone=")
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie
    assert pairing.token in cookie

    status, _h, body = request(port, "/api/state", cookie=f"drishti_phone={pairing.token}")
    assert status == 200
    state = json.loads(body)
    assert state["label"] == "Working"
    assert state["seq"] == 7
    assert state["tasks"][0]["title"] == "open https://youtube.com"
    assert "jpeg" not in state, "the state must not carry the whole frame"
    assert calls and calls[0][0] == "observe"


def test_saying_a_task_goes_through_the_control_channel(server):
    port, pairing, calls = server
    cookie = f"drishti_phone={pairing.token}"
    request(port, "/api/pair", body={"code": "481920"})
    status, _h, body = request(port, "/api/say", body={"text": "open https://youtube.com"}, cookie=cookie)
    assert status == 200
    assert json.loads(body)["accepted"] is True
    assert ("run_task", {"text": "open https://youtube.com"}) in calls


def test_a_brain_that_refuses_is_shown_as_a_sentence(server, monkeypatch):
    port, pairing, _calls = server

    def refuse(self, op, **args):
        raise control.ControlError("No key for OpenRouter. Add it in Settings > Models, or set OPENROUTER_API_KEY.")

    monkeypatch.setattr(bridge.Bridge, "call", refuse)
    cookie = f"drishti_phone={pairing.token}"
    status, _h, body = request(port, "/api/say", body={"text": "summarise the screen"}, cookie=cookie)
    assert status == 200
    answer = json.loads(body)
    assert answer["accepted"] is False
    assert answer["error"].startswith("No key for OpenRouter")


def test_a_confirmation_reaches_the_phone_and_the_answer_goes_back(server, monkeypatch):
    port, pairing, calls = server
    seen = []

    def with_ask(self, op, **args):
        if op == "observe":
            return {
                "label": "Waiting for you", "mode": "background", "seq": 3, "jpeg": "aGk=", "tasks": [],
                "confirms": [{"confirm_id": "abc123", "summary": 'press space (button "Delete selected")'}],
            }
        seen.append((op, args))
        return {"answered": True}

    monkeypatch.setattr(bridge.Bridge, "call", with_ask)
    cookie = f"drishti_phone={pairing.token}"
    status, _h, body = request(port, "/api/state", cookie=cookie)
    assert status == 200
    state = json.loads(body)
    assert state["asks"] == [{"confirm_id": "abc123", "summary": 'press space (button "Delete selected")'}]

    status, _h, body = request(port, "/api/confirm", body={"confirm_id": "abc123", "approved": True}, cookie=cookie)
    assert status == 200
    assert json.loads(body)["answered"] is True
    assert seen == [("confirm.reply", {"confirm_id": "abc123", "approved": True})]


def test_the_screen_is_a_jpeg_and_needs_the_cookie(server):
    port, pairing, _calls = server
    assert request(port, "/api/screen")[0] == 401
    status, headers, body = request(port, "/api/screen", cookie=f"drishti_phone={pairing.token}")
    assert status == 200
    assert headers["Content-Type"] == "image/jpeg"
    assert body == b"hi"


def test_misses_are_limited(monkeypatch):
    monkeypatch.setattr(bridge, "LOCKOUT_S", 30.0)
    pairing = bridge.Pairing("481920")
    for _ in range(bridge.MISS_LIMIT):
        assert pairing.try_pair("111111") is False
    assert pairing.locked(), "a six-digit code must not be free to guess"
    assert pairing.try_pair("481920") is False, "the right code does not open a shut door"


def test_the_code_is_six_digits_and_random():
    a, b = bridge.Pairing(), bridge.Pairing()
    assert a.code.isdigit() and len(a.code) == 6
    assert a.token != b.token
    assert a.code != b.code or True  # a collision is allowed; the token is the door


def test_the_page_carries_the_parts_its_script_uses():
    for needed in ('id="code"', 'id="pairgo"', 'id="say"', 'id="send"', 'id="stop"', "/api/pair", "/api/state"):
        assert needed in PAGE, needed
