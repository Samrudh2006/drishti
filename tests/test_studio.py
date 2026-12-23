"""Tests for Drishti Studio unified desktop UI and local HTTP/SSE server."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from drishti.studio import StudioState, make_server


def _get(url: str) -> tuple[int, str]:
    with urlopen(url, timeout=5) as resp:
        return int(resp.status), resp.read().decode("utf-8")


def _post(url: str, payload: dict[str, object]) -> tuple[int, dict[str, object]]:
    req = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(req, timeout=5) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        return int(exc.code), json.loads(exc.read().decode("utf-8"))


def test_studio_serves_ui_status_and_config() -> None:
    state = StudioState(live=False)
    server = make_server(state, port=0)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        code, html = _get(f"http://127.0.0.1:{port}/")
        assert code == 200
        assert "Drishti Studio" in html

        code, raw = _get(f"http://127.0.0.1:{port}/api/status")
        assert code == 200
        status = json.loads(raw)
        assert status["live"] is False
        assert status["running"] is False
        assert isinstance(status["ollama_models"], list)
        assert isinstance(status["pieces"], list) and len(status["pieces"]) > 0

        code, undo_res = _post(f"http://127.0.0.1:{port}/api/undo", {"dry_run": True})
        assert code == 200 and "output" in undo_res

        code, res = _post(
            f"http://127.0.0.1:{port}/api/config",
            {"provider": "openrouter:google/gemini-3.1-flash-lite", "api_key": "test-key-123"},
        )
        assert code == 200 and res["ok"] is True
        assert state.has_key() is True

        code, bad = _post(f"http://127.0.0.1:{port}/api/run", {"text": "   "})
        assert code == 400 and "error" in bad
    finally:
        server.shutdown()
        server.server_close()


def test_studio_runs_fake_demo_and_streams_events() -> None:
    state = StudioState(live=False)
    sub = state.subscribe()
    server = make_server(state, port=0)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        code, res = _post(
            f"http://127.0.0.1:{port}/api/run",
            {"text": "hi", "live": False, "provider": "fake:demo"},
        )
        assert code == 200 and res["ok"] is True

        events: list[dict[str, object]] = []
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            ev = sub.get(timeout=5.0)
            events.append(ev)
            if ev.get("kind") == "done":
                break
        assert any(e.get("kind") == "done" for e in events), events
        assert any(e.get("kind") == "log" for e in events), events
    finally:
        state.stop_run()
        server.shutdown()
        server.server_close()


def test_cli_app_help() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "drishti", "app", "--help"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert proc.returncode == 0
    assert "--live" in proc.stdout
    assert "--browser" in proc.stdout
    assert "--no-open" in proc.stdout
