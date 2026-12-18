"""Manual Linux runner proof against a real Quick Tunnel, with a synthetic brain.

No laptop, account, model key, real screen or real task is involved. The CLI
polls for a publicly reachable HTTPS challenge for up to 90 seconds. A failed
or timed-out tunnel is a failed proof, not a skipped check.
"""

from __future__ import annotations

import base64
import html
import json
import os
import re
import signal
import socketserver
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlencode


def curl(
    url: str, *, headers: dict[str, str] | None = None, data: str | None = None
) -> tuple[int, dict[str, str], str]:
    # Send fixture credentials through stdin rather than command arguments/logs.
    opts = [f"url = {json.dumps(url)}"]
    for key, value in (headers or {}).items():
        opts.append(f"header = {json.dumps(f'{key}: {value}')}")
    if data is not None:
        opts.append(f"data = {json.dumps(data)}")
    result = subprocess.run(
        ["curl", "--disable", "--silent", "--show-error", "--include", "--max-time", "10", "--config", "-"],
        input="\n".join(opts),
        text=True,
        capture_output=True,
        check=True,
    )
    head, _, body = result.stdout.partition("\n\n")
    first, *lines = head.splitlines()
    response_headers = {k.lower(): v.strip() for line in lines if ":" in line for k, v in [line.split(":", 1)]}
    return int(first.split()[1]), response_headers, body


def require(step: str, actual: int, wanted: int) -> None:
    print(f"{step}: HTTP {actual} (expected {wanted})", flush=True)
    if actual != wanted:
        raise RuntimeError(f"{step}: expected HTTP {wanted}, got {actual}")


class Control(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        req = json.loads(self.rfile.readline())
        if req.get("op") != "observe":
            raise RuntimeError("smoke test should only observe a synthetic state")
        value = {"label": "Synthetic tunnel proof", "mode": "dry-run", "seq": 1, "tasks": []}
        self.wfile.write(json.dumps({"value": value}).encode() + b"\n")


def probe(
    child: subprocess.Popen[str],
    *,
    on_output: Callable[[str], None] | None = None,
    expected_state: dict[str, object] | None = None,
) -> None:
    assert child.stdout is not None
    url, local = "", ""
    for line in child.stdout:
        if on_output is not None:
            on_output(line)
        if line.startswith("phone page: "):
            url = line.split()[-1]
            print(f"Public HTTPS endpoint: {url}", flush=True)
        elif line.startswith("on this PC: "):
            local = line.split()[3].removesuffix("/consent")
            break
    if not url or not local:
        raise RuntimeError(f"Drishti never printed a verified phone URL (exit {child.wait()})")

    status, headers, _ = curl(url)
    require("Anonymous public page", status, 401)
    if "cf-ray" not in headers or "www-authenticate" not in headers:
        raise RuntimeError("expected the Cloudflare edge and Drishti's challenge on the same response")
    for path in ("/api/state", "/api/screen", "/consent", "/health", "/logs", "/static/app.js", "/v1/session"):
        require(f"Anonymous {path}", curl(url + path)[0], 401)

    status, _headers, body = curl(local + "/consent")
    require("Desktop-only pairing page", status, 200)
    match = re.search(r"<code[^>]*>([^<]+)</code>", body)
    if not match or url not in body:
        raise RuntimeError("the pairing page did not show the test password and verified URL")
    password = html.unescape(match[1])
    auth = "Basic " + base64.b64encode(f"drishti:{password}".encode()).decode()
    status, headers, _ = curl(url, headers={"Authorization": auth})
    require("Password opens the public pairing page", status, 200)
    invite = headers["set-cookie"].split(";")[0]
    require(
        "Password is not a pairing token",
        curl(url + "/api/state", headers={"Authorization": auth, "Cookie": invite})[0],
        401,
    )
    phone = {"Cookie": invite, "Content-Type": "application/json", "Origin": url}
    status, headers, body = curl(url + "/api/ask", headers=phone, data="{}")
    require("Public phone requests pairing", status, 200)
    ask = headers["set-cookie"].split(";")[0]
    code = json.loads(body)["code"]
    require(
        "Laptop approves the code",
        curl(local + "/api/consent", headers={"Origin": local}, data=urlencode({"code": code}))[0],
        200,
    )
    phone["Cookie"] = f"{invite}; {ask}"
    status, headers, body = curl(url + "/api/ask", headers=phone, data="{}")
    require("Public phone redeems its own pairing", status, 200)
    token = headers["set-cookie"]
    if (
        not all(attr in token for attr in ("Secure", "HttpOnly", "SameSite=Strict"))
        or json.loads(body)["state"] != "paired"
    ):
        raise RuntimeError("expected a secure phone pairing cookie")
    status, headers, body = curl(url + "/api/state", headers={"Cookie": token.split(";")[0]})
    require("Paired public access to synthetic state", status, 200)
    state = json.loads(body)
    expected = {"label": "Synthetic tunnel proof"} if expected_state is None else expected_state
    if "cf-ray" not in headers or any(state.get(key) != value for key, value in expected.items()):
        raise RuntimeError("did not get the test state through the public edge")
    print(f"Paired public state matched synthetic markers: {expected}", flush=True)


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="drishti-tunnel-proof-") as home:
        dot = Path(home) / ".drishti"
        dot.mkdir(mode=0o700)
        with socketserver.TCPServer(("127.0.0.1", 0), socketserver.BaseRequestHandler) as brain:
            port = brain.server_address[1]
            with socketserver.UnixStreamServer(str(dot / f"control-{port}.sock"), Control) as control:
                threading.Thread(target=control.serve_forever, daemon=True).start()
                env = {**os.environ, "HOME": home, "DRISHTI_HOME": home, "DRISHTI_DATA_DIR": home}
                with subprocess.Popen(
                    [sys.executable, "-m", "drishti", "tunnel", "--brain-port", str(port), "--consent-port", "0"],
                    stdout=subprocess.PIPE,
                    text=True,
                    env=env,
                ) as child:
                    try:
                        probe(child)
                    finally:
                        if child.poll() is None:
                            child.send_signal(signal.SIGINT)
                            child.wait(timeout=15)
                        control.shutdown()


if __name__ == "__main__":
    main()
