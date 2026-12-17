"""Real HTTP requests to the two loopback listeners used by `drishti tunnel`."""

from __future__ import annotations

import base64
import http.client
import json
import socket
import urllib.parse
from contextlib import closing
from http.cookies import SimpleCookie

import pytest

from drishti.config import Config, load_config
from drishti.phone import bridge, tunnel

URL = "https://phone.example.test"
HOST = "phone.example.test"


@pytest.fixture
def listeners(monkeypatch):
    calls = []

    def call(_self, op, **args):
        calls.append((op, args))
        return {"label": "private task and screen", "seq": 1, "jpeg": "aGk="}

    monkeypatch.setattr(bridge.Bridge, "call", call)
    with tunnel.endpoints(8765, 0, 0) as (port, remote):
        remote.url = URL
        remote.ready = True
        yield port, remote, calls


def request(port, method, path, *, body=None, headers=None, desktop=False):
    headers = {"Host": f"127.0.0.1:{port}" if desktop else HOST, **(headers or {})}
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=2)) as conn:
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        return response.status, {k.lower(): v for k, v in response.getheaders()}, response.read()


def password(remote):
    return "Basic " + base64.b64encode(f"drishti:{remote.password}".encode()).decode()


def cookie(headers, name):
    value = headers["set-cookie"]
    got = SimpleCookie(value)[name]
    assert got["secure"] and got["httponly"] and got["samesite"] == "Strict" and got["path"] == "/"
    assert not got["domain"]
    return f"{name}={got.value}"


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/"),
        ("GET", "/index.html"),
        ("GET", "/consent"),
        ("GET", "/api/state"),
        ("GET", "/api/screen"),
        ("GET", "/health"),
        ("GET", "/healthz"),
        ("GET", "/metrics"),
        ("GET", "/logs"),
        ("GET", "/static/app.js"),
        ("GET", "/favicon.ico"),
        ("POST", "/api/ask"),
        ("POST", "/api/consent"),
        ("POST", "/api/say"),
        ("POST", "/api/confirm"),
        ("POST", "/api/stop"),
        ("POST", "/api/pause"),
        ("POST", "/api/resume"),
        ("POST", "/api/revoke"),
        ("HEAD", "/api/state"),
        ("OPTIONS", "/api/state"),
        ("PUT", "/api/state"),
        ("TRACE", "/"),
    ],
)
def test_no_route_or_method_serves_anything_without_auth(listeners, method, path):
    port, _remote, calls = listeners
    status, headers, body = request(port, method, path, body=b"{}" if method == "POST" else None)
    assert status == 401
    assert headers["cache-control"] == "no-store"
    assert "set-cookie" not in headers
    assert body == (b"" if method == "HEAD" else b'{"error": "pair this phone first"}')
    assert calls == []


def test_forwarded_headers_and_wrong_cookie_do_not_authenticate(listeners):
    port, remote, calls = listeners
    status, _h, _b = request(
        port,
        "POST",
        "/api/consent",
        body="code=123456",
        headers={
            "Host": f"127.0.0.1:{remote.consent_port}",
            "Origin": f"http://127.0.0.1:{remote.consent_port}",
            "X-Forwarded-For": "127.0.0.1",
            "X-Forwarded-Host": HOST,
            "CF-Connecting-IP": "127.0.0.1",
            "Cookie": "__Host-drishti_phone=not-a-token",
        },
    )
    assert status == 401 and calls == []
    assert request(port, "GET", "/", headers={"Authorization": "Basic bm90LXZhbGlk"})[0] == 401


def test_no_websocket_upgrade(listeners):
    port, _remote, calls = listeners
    status, headers, body = request(
        port,
        "GET",
        "/v1/session",
        headers={
            "Connection": "Upgrade",
            "Upgrade": "websocket",
            "Sec-WebSocket-Version": "13",
            "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ==",
        },
    )
    assert status == 401 and "sec-websocket-accept" not in headers and b"pair" in body and calls == []


def test_unauthorized_expect_continue_does_not_wait_for_body(listeners):
    port, _remote, _calls = listeners
    with socket.create_connection(("127.0.0.1", port), timeout=2) as sock:
        sock.sendall(
            b"POST /api/say HTTP/1.1\r\nHost: phone.example.test\r\nExpect: 100-continue\r\nContent-Length: 1000\r\n\r\n"
        )
        with sock.makefile("rb") as stream:
            assert stream.readline().startswith(b"HTTP/1.1 401 ")


def test_only_desktop_approval_issues_a_private_cookie_and_revoke_invalidates_it(listeners):
    port, remote, calls = listeners
    local = f"http://127.0.0.1:{remote.consent_port}"
    status, _h, body = request(remote.consent_port, "GET", "/consent", desktop=True)
    assert status == 200 and URL.encode() in body and remote.password.encode() in body
    assert request(remote.consent_port, "GET", "/consent")[0] == 403
    assert request(remote.consent_port, "GET", "/api/state", desktop=True)[0] == 404
    status, challenge, _body = request(port, "GET", "/")
    assert status == 401 and challenge["www-authenticate"].startswith("Basic ")
    creds = {"Authorization": password(remote)}
    status, h, body = request(port, "GET", "/", headers=creds)
    assert status == 200 and b"waiting for the PC" in body and remote.password.encode() not in body
    invite = cookie(h, "__Host-drishti_invite")
    assert request(port, "GET", "/api/state", headers={**creds, "Cookie": invite})[0] == 401
    assert request(port, "POST", "/api/say", body=b'{"text":"do it"}', headers={**creds, "Origin": URL})[0] == 401
    assert calls == []
    assert (
        request(port, "POST", "/api/ask", body=b"{}", headers={"Cookie": invite, "Origin": "https://other.test"})[0]
        == 403
    )
    phone = {"Cookie": invite, "Origin": URL, "Content-Type": "application/json"}
    status, h, body = request(port, "POST", "/api/ask", body=b"{}", headers=phone)
    assert status == 200 and json.loads(body)["state"] == "waiting"
    ask = cookie(h, "__Host-drishti_ask")
    code = json.loads(body)["code"]
    desktop = {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json", "Origin": local}
    form = urllib.parse.urlencode({"code": code})
    assert request(port, "POST", "/api/consent", body=form, headers={**phone, **desktop})[0] == 401
    assert (
        request(
            remote.consent_port, "POST", "/api/consent", body=form, desktop=True, headers={**desktop, "Origin": URL}
        )[0]
        == 403
    )
    assert request(remote.consent_port, "POST", "/api/consent", body=form, desktop=True, headers=desktop)[0] == 200
    # Someone else's request, with the same URL and invite, cannot redeem this phone's consent.
    status, h, body = request(port, "POST", "/api/ask", body=b"{}", headers=phone)
    assert status == 200 and json.loads(body)["state"] == "waiting"
    status, h, body = request(port, "POST", "/api/ask", body=b"{}", headers={**phone, "Cookie": f"{invite}; {ask}"})
    assert status == 200 and json.loads(body)["state"] == "paired"
    paired = cookie(h, "__Host-drishti_phone")
    status, _h, body = request(port, "GET", "/api/state", headers={"Cookie": paired})
    assert status == 200 and json.loads(body)["label"] == "private task and screen"
    assert request(port, "GET", "/api/screen", headers={"Cookie": paired})[2] == b"hi"
    for path in ("/consent", "/health", "/logs", "/static/app.js", "/v1/session"):
        assert request(port, "GET", path, headers={"Cookie": paired})[0] == 404
    assert request(port, "POST", "/api/consent", body=form, headers={**phone, "Cookie": paired})[0] == 404
    assert request(port, "POST", "/api/pause", body=b"{}", headers={"Cookie": paired})[0] == 403
    assert calls == [("observe", {}), ("observe", {})]
    assert request(port, "POST", "/api/revoke", body=b"{}", headers={**phone, "Cookie": paired})[0] == 200
    assert request(port, "GET", "/api/state", headers={"Cookie": paired})[0] == 401
    assert calls[-1] == ("revoke_all", {})


def test_tunnel_settings_ignore_cwd_but_use_trusted_config(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DRISHTI_HOME", str(tmp_path / "home"))
    (tmp_path / "drishti.toml").write_text("tunnel-brain-port = 9444\n", encoding="utf-8")
    assert load_config().tunnel_brain_port == 8765
    assert load_config(tmp_path / "drishti.toml").tunnel_brain_port == 9444
    assert load_config(overrides={"tunnel_brain_port": 9445}).tunnel_brain_port == 9445


def test_missing_cloudflared_explains_manual_install(monkeypatch, capsys):
    monkeypatch.setattr(tunnel, "find_cloudflared", lambda: None)
    assert tunnel.run(Config()) == 2
    assert tunnel.INSTALL in capsys.readouterr().err


@pytest.mark.parametrize(
    "origin",
    [
        "http://phone.example.test",
        "https://user@phone.example.test",
        "https://phone.example.test/path",
        "https://phone.example.test:123",
        "https://localhost",
    ],
)
def test_named_origin_refuses_ambiguous_or_insecure_urls(origin):
    with pytest.raises(tunnel.TunnelError):
        tunnel._url(origin)


def test_edge_check_needs_the_actual_auth_challenge(monkeypatch):
    class Response:
        status = 401

        def getheader(self, _name):
            return 'Basic realm="Drishti phone"'

        def read(self, _size):
            return b'{"error": "pair this phone first"}'

    class TLS:
        def __init__(self, host, timeout):
            assert host == HOST and timeout > 0

        def request(self, method, path):
            assert (method, path) == ("GET", "/")  # no credentials or body

        def close(self):
            self.closed = True

        def getresponse(self):
            return Response()

    monkeypatch.setattr(tunnel.http.client, "HTTPSConnection", TLS)
    monkeypatch.setattr(tunnel, "EDGE_TIMEOUT", 0)
    tunnel._check_edge(URL)
    Response.status = 200
    with pytest.raises(tunnel.TunnelError, match="unexpected HTTP 200"):
        tunnel._check_edge(URL)


def test_edge_dns_failure_closes_without_announcing_a_usable_link(monkeypatch, capsys):
    from contextlib import contextmanager

    class TLS:
        def __init__(self, host, timeout):
            pass

        def request(self, _method, _path):
            raise socket.gaierror("no public DNS")

        def close(self):
            pass

    class Connector:
        stopped = False

    @contextmanager
    def cf(_exe, _port):
        try:
            yield Connector(), URL
        finally:
            Connector.stopped = True

    monkeypatch.setattr(tunnel.http.client, "HTTPSConnection", TLS)
    monkeypatch.setattr(tunnel.ready, "wait_until_listening", lambda *_: None)
    monkeypatch.setattr(tunnel, "_cloudflared", cf)
    monkeypatch.setattr(tunnel, "find_cloudflared", lambda: "cloudflared")
    monkeypatch.setattr(tunnel, "EDGE_TIMEOUT", 0)
    assert tunnel.run(Config(tunnel_consent_port=0)) == 2
    out = capsys.readouterr()
    assert "phone page:" not in out.out
    assert "public hostname did not resolve" in out.err
    assert Connector.stopped
