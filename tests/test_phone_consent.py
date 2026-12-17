"""The code is shown on the phone, and typed on the PC's consent page.

Three rules, each with a test that fails if it drifts:

* nothing behind the page is served before a person at the PC answers the code;
* the answer is only taken from the PC itself and only from the same origin, so
  a page on another host cannot answer it for them;
* the code travels from the phone's screen to the PC's keyboard and nowhere
  else - not in a URL, not in a cookie, not in anything sent to the brain, and
  not in a chat message, which is why the phone has no box to type it into.
"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.parse
import urllib.request

import pytest

from drishti.phone import bridge, consent


@pytest.fixture()
def server(monkeypatch):
    calls: list[tuple[str, dict]] = []

    def fake_call(self, op, **args):
        calls.append((op, args))
        if op == "observe":
            return {"label": "Working", "mode": "background", "seq": 7, "jpeg": "aGk=", "tasks": []}
        return {}

    monkeypatch.setattr(bridge.Bridge, "call", fake_call)
    httpd, pairing = bridge.start(brain_port=8765, host="127.0.0.1", port=0, code="481920")
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield port, pairing, calls
    finally:
        httpd.shutdown()
        httpd.server_close()


def request(port: int, path: str, *, body=None, form=None, cookie: str | None = None, headers: dict | None = None):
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


def ask(port: int, cookie: str | None = None):
    status, headers, body = request(port, "/api/ask", body={}, cookie=cookie)
    assert status == 200, body
    return json.loads(body), headers


def test_the_phone_is_shown_a_code_and_nothing_is_served_before_the_pc_answers(server):
    port, _pairing, calls = server
    shown, headers = ask(port)
    assert shown["code"].isdigit() and len(shown["code"]) == 6
    assert shown["state"] == "waiting"
    assert "/consent" in shown["consent"], "the phone must be able to say where the code goes"

    for path in ("/api/state", "/api/screen"):
        status, _h, body = request(port, path)
        assert status == 401, path
        assert b"pair" in body
    assert calls == [], "an unpaired request must not reach the brain"


def test_the_code_is_never_in_a_url_a_cookie_or_anything_sent_to_the_brain(server):
    port, pairing, calls = server
    shown, headers = ask(port)
    code = shown["code"]
    ask_cookie = headers["Set-Cookie"]
    assert "HttpOnly" in ask_cookie and "SameSite=Strict" in ask_cookie
    assert code not in ask_cookie, "the code must not ride in the cookie"
    assert code not in json.dumps(shown["consent"]), "the code must not be in a link"

    # The consent answer is the only place it is ever written down, and it is
    # written by the PC's own keyboard.
    request(port, "/api/consent", form={"code": code}, headers={"Origin": f"http://127.0.0.1:{port}"})
    admitted, headers = ask(port, cookie=ask_cookie)
    assert admitted["state"] == "paired"
    assert "drishti_phone=" in headers.get("Set-Cookie", "")
    assert code not in json.dumps(calls), "the pairing code must never reach the brain"


def test_a_code_in_a_link_is_refused_and_pairs_nothing(server):
    port, pairing, _calls = server
    shown, _h = ask(port)
    status, _h, body = request(port, f"/consent?code={shown['code']}")
    assert status == 400
    assert b"typed on this PC" in body
    assert pairing.paired is False
    assert request(port, "/api/state")[0] == 401


def test_the_pc_types_the_code_and_the_phone_is_admitted(server):
    port, pairing, calls = server
    shown, headers = ask(port)
    status, _h, body = request(
        port, "/api/consent", form={"code": shown["code"]}, headers={"Origin": f"http://127.0.0.1:{port}"}
    )
    assert status == 200, body
    assert json.loads(body)["approved"] is True
    assert pairing.paired is True

    admitted, headers = ask(port, cookie=headers["Set-Cookie"])
    assert admitted["state"] == "paired"
    cookie = headers["Set-Cookie"].split(";")[0]
    status, _h, body = request(port, "/api/state", cookie=cookie)
    assert status == 200
    assert json.loads(body)["label"] == "Working"
    assert calls and calls[0][0] == "observe"


def test_a_consent_from_another_origin_is_refused(server):
    port, pairing, _calls = server
    shown, _h = ask(port)
    status, _h, body = request(
        port, "/api/consent", form={"code": shown["code"]}, headers={"Origin": "http://evil.example"}
    )
    assert status == 403
    assert b"same host" in body
    assert pairing.paired is False


def test_a_consent_from_another_machine_is_refused():
    """The page is served by this PC, to this PC, and nobody else on the network."""
    assert consent.may_answer("127.0.0.1", "http://127.0.0.1:8787", "127.0.0.1:8787", "http")[0] is True
    allowed, why = consent.may_answer("192.168.1.7", "http://127.0.0.1:8787", "127.0.0.1:8787", "http")
    assert allowed is False and "PC itself" in why
    allowed, why = consent.may_answer("::1", "http://127.0.0.1:8787", "127.0.0.1:8787", "http")
    assert allowed is True, "the loopback address has a second spelling"


def test_a_consent_with_no_origin_is_refused():
    allowed, why = consent.may_answer("127.0.0.1", None, "127.0.0.1:8787", "http")
    assert allowed is False and "same host" in why


def test_a_wrong_code_is_refused_and_the_door_shuts_after_a_few(monkeypatch):
    monkeypatch.setattr(consent, "LOCKOUT_S", 30.0)
    desk = consent.ConsentDesk(code="481920")
    desk.ask(label="a phone")
    for _ in range(consent.MISS_LIMIT):
        assert desk.approve("000000") is None
    assert desk.locked(), "a six-digit code must not be free to guess"
    assert desk.approve("481920") is None, "the right code does not open a shut door"


def test_the_code_expires_and_a_new_one_replaces_the_old():
    now = [0.0]
    desk = consent.ConsentDesk(clock=lambda: now[0])
    first = desk.ask(label="a phone")
    now[0] = consent.CODE_TTL_S + 1
    assert desk.approve(first.code) is None, "an expired code must not work"

    # The same asker asking again keeps one code, and retires the one it had.
    fresh = desk.ask(label="a phone", ask_id="phone-a")
    again = desk.ask(label="a phone", ask_id="phone-a")
    assert desk.approve(fresh.code) is None, "asking again retires the code that was showing"
    assert desk.approve(again.code) is not None

    # A different asker gets its own code, and asking does not retire anyone else's.
    one = desk.ask(label="a phone", ask_id="phone-b")
    other = desk.ask(label="a phone", ask_id="phone-c")
    assert desk.approve(other.code) is not None, "another phone's code still works"
    assert desk.approve(one.code) is not None, "and the first phone's code was never retired"


def test_an_approved_code_is_single_use(server):
    port, _pairing, _calls = server
    shown, _h = ask(port)
    origin = {"Origin": f"http://127.0.0.1:{port}"}
    assert request(port, "/api/consent", form={"code": shown["code"]}, headers=origin)[0] == 200
    assert request(port, "/api/consent", form={"code": shown["code"]}, headers=origin)[0] == 403


def test_revoke_unpairs_the_phone_for_real(server):
    port, pairing, _calls = server
    shown, headers = ask(port)
    request(port, "/api/consent", form={"code": shown["code"]}, headers={"Origin": f"http://127.0.0.1:{port}"})
    admitted, headers = ask(port, cookie=headers["Set-Cookie"])
    cookie = headers["Set-Cookie"].split(";")[0]
    assert request(port, "/api/state", cookie=cookie)[0] == 200

    pairing.revoke()
    assert pairing.paired is False
    assert request(port, "/api/state", cookie=cookie)[0] == 401, "an old cookie must not survive a revoke"

    # The next ask starts over with a fresh code and no admission.
    fresh, headers = ask(port)
    assert fresh["state"] == "waiting"
    assert request(port, "/api/state", cookie=headers["Set-Cookie"].split(";")[0])[0] == 401


def test_the_page_shows_the_code_and_has_no_box_to_type_it():
    from drishti.phone.page import CONSENT, PAGE

    assert 'id="code"' in PAGE
    assert 'id="pair"' in PAGE
    assert 'id="pairgo"' not in PAGE, "there is no place on the phone to type the code"
    assert "/api/ask" in PAGE and "/api/consent" not in PAGE, "the phone never posts the answer"
    assert 'name="code"' in CONSENT


def test_the_first_phone_to_pair_does_not_let_in_the_second(server):
    """The answer is about the device that asked, so the cookie is too."""
    port, pairing, _calls = server
    origin = {"Origin": f"http://127.0.0.1:{port}"}

    shown_a, headers_a = ask(port)
    request(port, "/api/consent", form={"code": shown_a["code"]}, headers=origin)
    body, headers_a = ask(port, cookie=headers_a["Set-Cookie"])
    assert body["state"] == "paired"
    cookie_a = headers_a["Set-Cookie"].split(";")[0]
    assert request(port, "/api/state", cookie=cookie_a)[0] == 200

    # A second phone opens the page: it gets a code to be answered, not a way in.
    shown_b, headers_b = ask(port)
    assert shown_b["state"] == "waiting"
    assert "drishti_phone" not in (headers_b.get("Set-Cookie") or "")
    assert request(port, "/api/state", cookie=headers_b["Set-Cookie"].split(";")[0])[0] == 401
    # And the first phone still works: being asked again is not being let out.
    assert request(port, "/api/state", cookie=cookie_a)[0] == 200
    assert pairing.paired is True
