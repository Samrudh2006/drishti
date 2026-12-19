"""Run a phone origin, not a tunnel to the raw brain or the LAN phone server."""

from __future__ import annotations

import http.client
import os
import queue
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from drishti.config import Config
from drishti.phone import bridge, ready

INSTALL = "https://developers.cloudflare.com/tunnel/downloads/"
LOOPBACK = "127.0.0.1"
URL = re.compile(r"\bhttps://[a-z0-9-]+\.trycloudflare\.com(?=\s|$)")
DNS_NAME = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")
START_TIMEOUT = 45.0
EDGE_TIMEOUT = 90.0


class TunnelError(RuntimeError):
    """A tunnel could not be started or kept up."""


def find_cloudflared() -> Path | None:
    # Unlike an unqualified lookup on Windows, this never searches the current
    # directory implicitly, or searches a relative entry supplied in PATH.
    name = "cloudflared.exe" if os.name == "nt" else "cloudflared"
    for entry in os.get_exec_path():
        candidate = Path(entry) / name
        if candidate.is_absolute() and candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate.resolve()
    return None


def _url(raw: str) -> str:
    parts = urlsplit(raw)
    if (
        parts.scheme != "https"
        or not DNS_NAME.fullmatch(parts.netloc)
        or parts.path not in ("", "/")
        or raw.rstrip("/") != f"https://{parts.netloc}"
    ):
        raise TunnelError("--origin-only must be an HTTPS hostname, with no path, port or credentials")
    return f"https://{parts.netloc}"


class _PhoneServer(ThreadingHTTPServer):
    daemon_threads = True

    def get_request(self) -> tuple[socket.socket, tuple[str, int]]:
        conn, addr = super().get_request()
        conn.settimeout(10)
        return conn, addr


def _start(stack: ExitStack, server: ThreadingHTTPServer) -> int:
    stack.callback(server.server_close)
    threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.1}, name="drishti-tunnel-http", daemon=True
    ).start()
    stack.callback(server.shutdown)
    return int(server.server_address[1])


@contextmanager
def endpoints(brain_port: int, consent_port: int, origin_port: int) -> Iterator[tuple[int, bridge.RemotePairing]]:
    pairing = bridge.Pairing()
    app = bridge.Bridge(brain_port, pairing)
    remote = bridge.RemotePairing(secrets.token_urlsafe(16), secrets.token_urlsafe(24), 0)
    with ExitStack() as stack:
        desktop = _PhoneServer((LOOPBACK, consent_port), bridge.handler_for(app, pairing, remote=remote, desktop=True))
        remote.consent_port = _start(stack, desktop)
        origin = _PhoneServer((LOOPBACK, origin_port), bridge.handler_for(app, pairing, remote=remote))
        port = _start(stack, origin)
        yield port, remote


def _env() -> dict[str, str]:
    # Drishti's model keys and existing cloudflared tunnel credentials have no
    # reason to reach this child. Keep only platform and networking settings.
    permitted = {
        "path",
        "home",
        "userprofile",
        "systemroot",
        "windir",
        "temp",
        "tmp",
        "tmpdir",
        "http_proxy",
        "https_proxy",
        "no_proxy",
        "ssl_cert_dir",
        "ssl_cert_file",
    }
    return {k: v for k, v in os.environ.items() if k.lower() in permitted}


def _read_cloudflared(proc: subprocess.Popen[str], startup: queue.Queue[str | None]) -> None:
    assert proc.stdout is not None
    has_url, connected = False, False
    try:
        for line in proc.stdout:
            if has_url and connected:
                continue  # Drain the pipe but never print request headers or credentials.
            if not has_url and (match := URL.search(line)):
                startup.put(match[0])
                has_url = True
            if not connected and "Registered tunnel connection" in line:
                startup.put("connected")
                connected = True
    finally:
        startup.put(None)


def _wait_for_url(startup: queue.Queue[str | None], proc: subprocess.Popen[str]) -> str:
    deadline = time.monotonic() + START_TIMEOUT
    url = ""
    connected = False
    while not (url and connected):
        try:
            message = startup.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty:
            raise TunnelError("cloudflared did not connect within 45 seconds; check Cloudflare connectivity") from None
        if message is None:
            raise TunnelError(f"cloudflared exited before the Quick Tunnel connected (exit {proc.wait()})")
        if message == "connected":
            connected = True
        else:
            url = message
    return url


@contextmanager
def _cloudflared(exe: Path, port: int) -> Iterator[tuple[subprocess.Popen[str], str]]:
    # An explicit empty config prevents an existing named tunnel config from
    # taking precedence over this one loopback service.
    with tempfile.TemporaryDirectory(prefix="drishti-quick-") as folder:
        empty = Path(folder) / "config.yml"
        empty.write_text("{}\n", encoding="utf-8")
        process = subprocess.Popen(
            [
                str(exe),
                "tunnel",
                "--config",
                str(empty),
                "--no-autoupdate",
                "--metrics",
                "127.0.0.1:0",
                "--loglevel",
                "info",
                "--url",
                f"http://{LOOPBACK}:{port}",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=_env(),
        )
        try:
            startup: queue.Queue[str | None] = queue.Queue()
            reader = threading.Thread(target=_read_cloudflared, args=(process, startup), daemon=True)
            reader.start()
            yield process, _wait_for_url(startup, process)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            reader.join(timeout=1)
            assert process.stdout is not None
            process.stdout.close()


def _check_edge(url: str) -> None:
    # A connector registration and a URL in the logs do not mean public DNS or
    # routing is ready. Verify HTTPS and the origin's challenge without sending
    # a secret, following redirects, or touching the brain.
    host = urlsplit(url).netloc
    deadline = time.monotonic() + EDGE_TIMEOUT
    failure = "no HTTPS response"
    while True:
        conn = http.client.HTTPSConnection(host, timeout=3)
        try:
            conn.request("GET", "/")
            response = conn.getresponse()
            if (
                response.status == 401
                and response.getheader("WWW-Authenticate") == 'Basic realm="Drishti phone"'
                and response.read(96) == b'{"error": "pair this phone first"}'
            ):
                return
            failure = f"unexpected HTTP {response.status} instead of Drishti's sign-in challenge"
        except socket.gaierror:
            failure = "public hostname did not resolve"
        except (OSError, http.client.HTTPException):
            failure = "no verified HTTPS response"
        finally:
            conn.close()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TunnelError(f"Cloudflare advertised {url}, but {failure}; the Quick Tunnel was closed")
        time.sleep(min(2, remaining))


def run(cfg: Config, origin_only: str | None = None) -> int:
    from drishti import offline

    if offline.on(cfg):
        print(f"error: {offline.feature_refused('the phone tunnel', 'Cloudflare')}", file=sys.stderr)
        return 2
    brain_port = cfg.tunnel_brain_port
    if not 1 <= brain_port <= 65535 or not all(
        0 <= port <= 65535 for port in (cfg.tunnel_consent_port, cfg.tunnel_origin_port)
    ):
        print("error: brain port must be 1-65535; consent and origin ports must be 0-65535", file=sys.stderr)
        return 2
    exe = find_cloudflared() if origin_only is None else None
    if origin_only is None and exe is None:
        print(f"error: cloudflared not found. Install it from {INSTALL} and put it on PATH.", file=sys.stderr)
        return 2
    try:
        url = _url(origin_only) if origin_only is not None else ""
        if origin_only is not None and not cfg.tunnel_origin_port:
            raise TunnelError("--origin-only needs a fixed --origin-port for the named tunnel")
        ready.wait_until_listening(LOOPBACK, brain_port)
        with ExitStack() as stack:
            port, remote = stack.enter_context(endpoints(brain_port, cfg.tunnel_consent_port, cfg.tunnel_origin_port))
            process = None
            if exe is not None:
                process, url = stack.enter_context(_cloudflared(exe, port))
            remote.url = url
            if process is not None:
                print("Checking the Quick Tunnel over public HTTPS (up to 90 seconds).", file=sys.stderr, flush=True)
                _check_edge(url)
                remote.ready = True
                print(f"phone page: {url}", flush=True)
            else:
                remote.ready = True
                print(f"configured named tunnel hostname (not checked): {url}", flush=True)
            print(f"on this PC: http://{LOOPBACK}:{remote.consent_port}/consent (password and pairing)", flush=True)
            if process is None:
                print(
                    f"authenticated origin: http://{LOOPBACK}:{port} (named tunnel; no connector started)", flush=True
                )
                threading.Event().wait()
            else:
                print("temporary Quick Tunnel; Ctrl+C closes it and unpairs every phone", flush=True)
                bridge.qr_lines(url)
                raise TunnelError(f"cloudflared stopped (exit {process.wait()}); the phone origin is closed")
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, TunnelError, ready.BrainNotUp) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0
