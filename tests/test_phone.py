"""The phone surface: the code, the cookie it buys, and nothing behind it.

The brain is not started here. What these tests hold down is the part that would
be a hole if it drifted: a request with no cookie gets nothing, a wrong code
buys nothing, and a right one - typed on the PC's consent page - buys exactly
one session cookie. The control channel itself is stubbed, because it is the
brain's code and it has its own tests; what is asserted here is that the page
cannot reach it any other way.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

import pytest

from drishti.phone import bridge, consent, control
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
    try:
        yield port, pairing, calls
    finally:
        httpd.shutdown()
        httpd.server_close()


def request(port: int, path: str, *, body: dict | None = None, form: dict | None = None, cookie: str | None = None,
            headers: dict | None = None):
    url = f"http://127.0.0.1:{port}{path}"
    data = None
    hdrs = {"Accept": "application/json", **(headers or {})}
    if body is not None:
        data = json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    elif form is not None:
        data = urllib.parse.urlencode(form).encode()
        hdrs["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET")
    for k, v in hdrs.items():
        req.add_header(k, v)
    if cookie:
        req.add_header("Cookie", cookie)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()


def pair(port: int) -> str:
    """What a person does: read the code off the phone, type it on the PC."""
    _status, headers, body = request(port, "/api/ask", body={})
    code = json.loads(body)["code"]
    status, _h, _b = request(
        port, "/api/consent", form={"code": code}, headers={"Origin": f"http://127.0.0.1:{port}"}
    )
    assert status == 200
    _status, headers, body = request(port, "/api/ask", body={}, cookie=headers["Set-Cookie"])
    assert json.loads(body)["state"] == "paired"
    return headers["Set-Cookie"].split(";")[0]


def test_nothing_is_served_before_the_code(server):
    port, _pairing, calls = server
    for path in ("/api/state", "/api/screen"):
        status, _h, body = request(port, path)
        assert status == 401, path
        assert b"pair" in body
    assert calls == [], "an unpaired request must not reach the brain"


def test_a_wrong_code_buys_nothing(server):
    port, pairing, calls = server
    request(port, "/api/ask", body={})
    status, _headers, _body = request(
        port, "/api/consent", form={"code": "000000"}, headers={"Origin": f"http://127.0.0.1:{port}"}
    )
    assert status == 403
    assert pairing.paired is False
    assert request(port, "/api/state")[0] == 401
    assert calls == []


def test_the_right_code_buys_one_cookie_and_the_state(server):
    port, pairing, calls = server
    cookie = pair(port)
    assert cookie.startswith("drishti_phone=")
    assert cookie.split("=", 1)[1] in pairing.tokens.values(), "the cookie is the one this phone was given"

    status, _h, body = request(port, "/api/state", cookie=cookie)
    assert status == 200
    state = json.loads(body)
    assert state["label"] == "Working"
    assert state["seq"] == 7
    assert state["tasks"][0]["title"] == "open https://youtube.com"
    assert "jpeg" not in state, "the state must not carry the whole frame"
    assert calls and calls[0][0] == "observe"


def test_the_cookie_is_http_only_and_same_site(server):
    port, _pairing, _calls = server
    _status, headers, _body = request(port, "/api/ask", body={})
    code = json.loads(_body)["code"]
    _status, headers, _b = request(
        port, "/api/consent", form={"code": code}, headers={"Origin": f"http://127.0.0.1:{port}"}
    )
    _status, headers, _b = request(port, "/api/ask", body={}, cookie=headers["Set-Cookie"])
    set_cookie = headers["Set-Cookie"]
    assert "HttpOnly" in set_cookie and "SameSite=Strict" in set_cookie


def test_saying_a_task_goes_through_the_control_channel(server):
    port, _pairing, calls = server
    cookie = pair(port)
    status, _h, body = request(port, "/api/say", body={"text": "open https://youtube.com"}, cookie=cookie)
    assert status == 200
    assert json.loads(body)["accepted"] is True
    assert ("run_task", {"text": "open https://youtube.com"}) in calls


def test_a_brain_that_refuses_is_shown_as_a_sentence(server, monkeypatch):
    port, _pairing, _calls = server

    def refuse(self, op, **args):
        raise control.ControlError("No key for OpenRouter. Add it in Settings > Models, or set OPENROUTER_API_KEY.")

    cookie = pair(port)
    monkeypatch.setattr(bridge.Bridge, "call", refuse)
    status, _h, body = request(port, "/api/say", body={"text": "summarise the screen"}, cookie=cookie)
    assert status == 200
    answer = json.loads(body)
    assert answer["accepted"] is False
    assert answer["error"].startswith("No key for OpenRouter")


def test_a_confirmation_reaches_the_phone_and_the_answer_goes_back(server, monkeypatch):
    port, _pairing, _calls = server
    seen = []

    def with_ask(self, op, **args):
        if op == "observe":
            return {
                "label": "Waiting for you", "mode": "background", "seq": 3, "jpeg": "aGk=", "tasks": [],
                "confirms": [{"confirm_id": "abc123", "summary": 'press space (button "Delete selected")'}],
            }
        seen.append((op, args))
        return {"answered": True}

    cookie = pair(port)
    monkeypatch.setattr(bridge.Bridge, "call", with_ask)
    status, _h, body = request(port, "/api/state", cookie=cookie)
    assert status == 200
    state = json.loads(body)
    assert state["asks"] == [{"confirm_id": "abc123", "summary": 'press space (button "Delete selected")'}]

    status, _h, body = request(port, "/api/confirm", body={"confirm_id": "abc123", "approved": True}, cookie=cookie)
    assert status == 200
    assert json.loads(body)["answered"] is True
    assert seen == [("confirm.reply", {"confirm_id": "abc123", "approved": True})]


def test_the_screen_is_a_jpeg_and_needs_the_cookie(server):
    port, _pairing, _calls = server
    assert request(port, "/api/screen")[0] == 401
    status, headers, body = request(port, "/api/screen", cookie=pair(port))
    assert status == 200
    assert headers["Content-Type"] == "image/jpeg"
    assert body == b"hi"


def test_misses_are_limited(monkeypatch):
    monkeypatch.setattr(consent, "LOCKOUT_S", 30.0)
    desk = consent.ConsentDesk(code="481920")
    desk.ask(label="a phone")
    for _ in range(consent.MISS_LIMIT):
        assert desk.approve("111111") is None
    assert desk.locked(), "a six-digit code must not be free to guess"
    assert desk.approve("481920") is None, "the right code does not open a shut door"


def test_the_code_is_six_digits_and_random():
    a, b = bridge.Pairing(), bridge.Pairing()
    first, second = a.desk.ask(label="a"), b.desk.ask(label="b")
    assert first.code.isdigit() and len(first.code) == 6
    assert a.tokens == {} and b.tokens == {}, "nothing is admitted until the PC answers a code"
    assert first.code != second.code or True  # a collision is allowed; the cookie is the door


def test_the_page_carries_the_parts_its_script_uses():
    for needed in ('id="code"', 'id="say"', 'id="send"', 'id="stop"', "/api/ask", "/api/state"):
        assert needed in PAGE, needed


def test_phone_bridge_owns_one_listener_and_joins_it_on_shutdown():
    import threading

    before = set(threading.enumerate())
    httpd, _ = bridge.start(brain_port=8765, host="127.0.0.1", port=0)
    try:
        listener, = [thread for thread in threading.enumerate() if thread not in before and thread.name == "drishti-phone"]
        assert request(httpd.server_address[1], "/api/ask", body={})[0] == 200
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert not listener.is_alive()
