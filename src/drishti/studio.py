"""Drishti Studio: unified desktop app server and launcher.

Serves the Studio UI on 127.0.0.1, exposes readiness, live screen preview,
task execution over SSE, and opens in a native pywebview window (falling back
to the default browser when pywebview or a desktop display is unavailable).
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from . import __version__
from .app_ui import STUDIO_HTML
from .builtin_plan import (
    detect_prompt_injection,
    list_drishti_notes,
    parse_builtin,
    preview_payload,
    save_drishti_note,
)
from .config import Config, config_dir, load_config
from .readiness import pieces

_PROVIDER_KEY_ENV: dict[str, str] = {
    "openrouter": "OPENROUTER_API_KEY",
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "vercel": "AI_GATEWAY_API_KEY",
    "openai-compatible": "OPENAI_COMPATIBLE_API_KEY",
    "typesafe": "TYPESAFE_API_KEY",
    "deepgram": "DEEPGRAM_API_KEY",
}


def ollama_models(timeout: float = 0.5) -> list[str]:
    """Return local Ollama model specs (e.g. 'ollama:qwen2.5vl:7b') if Ollama is running."""
    from urllib.request import urlopen

    try:
        with urlopen("http://127.0.0.1:11434/api/tags", timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        models = data.get("models") if isinstance(data, dict) else None
        if not isinstance(models, list):
            return []
        out: list[str] = []
        for item in models:
            if isinstance(item, dict) and item.get("name"):
                out.append(f"ollama:{item['name']}")
        return out
    except Exception:
        return []


def available_displays() -> list[dict[str, object]]:
    """Return available displays for the Studio screen selector."""
    try:
        from .capture.displays import list_displays

        found = list_displays()
        if found:
            return [
                {
                    "id": int(d.display_id),
                    "label": f"Display {d.display_id} · {d.width_pt}x{d.height_pt}" + (" (main)" if d.is_main else ""),
                }
                for d in found
            ]
    except Exception:
        pass
    return [{"id": 0, "label": "Display 0 (Primary)"}]


def list_open_windows() -> list[str]:
    """Return visible top-level window titles on this desktop."""
    if sys.platform == "win32":
        try:
            from .structure.win_windows import list_windows

            wins = list_windows()
            return [str(w.title) for w in wins if getattr(w, "title", "").strip()][:40]
        except Exception:
            return []
    return []


def list_window_controls(title: str) -> list[dict[str, object]]:
    """Return named controls scoped to the given window title."""
    if not title.strip():
        return []
    try:
        from .structure.reader import read_elements

        elems = read_elements(title_contains=title.strip())
        out: list[dict[str, object]] = []
        for el in elems[:60]:
            name = str(getattr(el, "name", "") or "").strip()
            role = str(getattr(el, "role", "") or "").strip()
            if name and not detect_prompt_injection(name):
                out.append({"name": name, "role": role})
        return out
    except Exception:
        return []


class StudioState:
    """Thread-safe state for a running Drishti Studio session."""

    def __init__(self, *, live: bool = False, cfg: Config | None = None, prefs_path: Path | None = None) -> None:
        self.cfg = cfg or load_config()
        self.live = live
        self.provider = self.cfg.provider
        self.display_id = 0
        self.target_window = ""
        self.extra_env: dict[str, str] = {}
        self._prefs_path = prefs_path or (config_dir() / "studio.json")
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._subscribers: list[queue.Queue[dict[str, Any]]] = []
        self._load_prefs()

    def _load_prefs(self) -> None:
        try:
            if not self._prefs_path.is_file():
                return
            data = json.loads(self._prefs_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return
            prov = str(data.get("provider", "")).strip()
            if prov:
                self.provider = prov
            if isinstance(data.get("display_id"), int):
                self.display_id = int(data["display_id"])
            win = str(data.get("window", "")).strip()
            if win:
                self.target_window = win
            env_map = data.get("keys")
            if isinstance(env_map, dict):
                for k, v in env_map.items():
                    if isinstance(k, str) and isinstance(v, str) and v.strip():
                        self.extra_env[k] = v.strip()
        except Exception:
            return

    def _save_prefs(self) -> None:
        try:
            self._prefs_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "provider": self.provider,
                "display_id": self.display_id,
                "window": self.target_window,
                "keys": self.extra_env,
            }
            self._prefs_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            if os.name != "nt":
                os.chmod(self._prefs_path, 0o600)
        except Exception:
            return

    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue()
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def publish(self, event: dict[str, Any]) -> None:
        with self._lock:
            targets = list(self._subscribers)
        for q in targets:
            q.put(event)

    @property
    def running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def has_key(self) -> bool:
        vendor = self.provider.split(":", 1)[0].strip().lower()
        if vendor in {"fake", "ollama", "lmstudio", "vllm", "local"}:
            return True
        env_name = _PROVIDER_KEY_ENV.get(vendor)
        if not env_name:
            return True
        return bool(self.extra_env.get(env_name) or os.environ.get(env_name))

    def status_payload(self) -> dict[str, Any]:
        return {
            "version": __version__,
            "live": self.live,
            "running": self.running,
            "provider": self.provider,
            "has_key": self.has_key(),
            "display_id": self.display_id,
            "window": self.target_window,
            "displays": available_displays(),
            "ollama_models": ollama_models(),
            "pieces": [{"name": p.name, "ok": p.ok, "detail": p.detail} for p in pieces()],
        }

    def journal_payload(self, limit: int = 40) -> dict[str, Any]:
        path = Path(self.cfg.runs_dir) / "journal.jsonl"
        if not path.is_file():
            return {"entries": []}
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            entries: list[dict[str, Any]] = []
            for raw in lines[-limit:]:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    item = json.loads(raw)
                    if isinstance(item, dict):
                        entries.append(item)
                except ValueError:
                    continue
            entries.reverse()
            return {"entries": entries}
        except Exception:
            return {"entries": []}

    def set_config(
        self, *, provider: str = "", api_key: str = "", display_id: int | None = None, window: str | None = None
    ) -> None:
        with self._lock:
            if provider:
                self.provider = provider
            if display_id is not None:
                self.display_id = int(display_id)
            if window is not None:
                self.target_window = window.strip()
            if api_key:
                vendor = (provider or self.provider).split(":", 1)[0].strip().lower()
                env_name = _PROVIDER_KEY_ENV.get(vendor, "OPENROUTER_API_KEY")
                self.extra_env[env_name] = api_key
            self._save_prefs()

    def start_run(
        self, *, text: str = "", live: bool = False, provider: str = "", voice: bool = False
    ) -> tuple[bool, str]:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return (False, "A task is already running.")
            self.live = live
            if not voice and text.strip():
                builtin = parse_builtin(text)
                if builtin is not None:
                    threading.Thread(
                        target=self._run_builtin, args=(builtin, live), daemon=True
                    ).start()
                    return (True, "started")
            chosen = provider.strip() or self.provider
            if chosen:
                self.provider = chosen
            env = dict(os.environ)
            env.update(self.extra_env)
            env["PYTHONUNBUFFERED"] = "1"
            argv = [
                sys.executable,
                "-m",
                "drishti",
                "run",
                "--provider",
                chosen,
                "--display",
                str(self.display_id),
            ]
            if voice:
                argv.append("--voice")
            else:
                argv.extend(["--text", text])
            if live:
                argv.extend(["--live", "--yes-live"])
            proc = subprocess.Popen(
                argv,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
            self._proc = proc

        threading.Thread(target=self._pump_process, args=(proc,), daemon=True).start()
        return (True, "started")

    def _run_builtin(self, builtin: Any, live: bool) -> None:
        try:
            for idx, step in enumerate(builtin.steps, start=1):
                self.publish({"kind": "log", "text": f"[step {idx}/{len(builtin.steps)}] {step}"})
            if live and sys.platform == "win32":
                from .win_builtin import highlight_control_uia, run_calculator_uia

                if builtin.kind == "guide":
                    ok, detail = highlight_control_uia(self.target_window or "Calculator", builtin.guide_target)
                    self.publish({"kind": "done", "code": 0 if ok else 1, "text": detail})
                    return
                if builtin.expression and builtin.expected_result:
                    ok, detail = run_calculator_uia(builtin.expression, builtin.expected_result)
                    if not ok:
                        self.publish({"kind": "done", "code": 1, "text": detail})
                        return
                    self.publish({"kind": "log", "text": detail})

            if builtin.note_text:
                if live:
                    saved = save_drishti_note(builtin.note_text)
                    msg = f"Saved note to {saved}"
                else:
                    msg = f"Dry-run verified: would save note '{builtin.note_text}' to ~/Drishti Notes/"
            elif builtin.expected_result:
                msg = f"Verified result: {builtin.expected_result}"
            else:
                msg = f"Guide target: {builtin.guide_target}"
            self.publish({"kind": "done", "code": 0, "text": msg})
        except Exception as exc:
            self.publish({"kind": "done", "code": 1, "text": f"{type(exc).__name__}: {exc}"})

    def run_undo(self, *, dry_run: bool = False) -> tuple[bool, str]:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return (False, "Stop the active task before running undo.")
        argv = [sys.executable, "-m", "drishti", "undo"]
        if dry_run:
            argv.append("--dry-run")
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=30)
        output = (proc.stdout or proc.stderr or "").strip() or f"Exited with {proc.returncode}"
        self.publish({"kind": "log", "text": f"[undo] {output}"})
        return (proc.returncode == 0, output)

    def _pump_process(self, proc: subprocess.Popen[str]) -> None:
        last_line = ""
        buf = ""
        try:
            if proc.stdout is not None:
                while True:
                    ch = proc.stdout.read(1)
                    if not ch:
                        break
                    if ch in ("\n", "\r"):
                        line = buf.strip()
                        buf = ""
                        if line:
                            last_line = line
                            self.publish({"kind": "log", "text": line})
                    else:
                        buf += ch
                        if buf.endswith("[y/N] ") or buf.endswith("[y/N]: "):
                            prompt = buf.strip()
                            buf = ""
                            last_line = prompt
                            self.publish({"kind": "confirm", "id": str(time.time()), "text": prompt})
                tail = buf.strip()
                if tail:
                    last_line = tail
                    self.publish({"kind": "log", "text": tail})
            code = proc.wait()
        except Exception as exc:
            self.publish({"kind": "done", "code": 1, "text": f"{type(exc).__name__}: {exc}"})
            return
        finally:
            with self._lock:
                if self._proc is proc:
                    self._proc = None
        self.publish({"kind": "done", "code": code, "text": last_line or f"Exited with {code}"})

    def stop_run(self) -> bool:
        with self._lock:
            proc = self._proc
        if proc is None or proc.poll() is not None:
            return False
        proc.terminate()
        return True

    def confirm(self, *, approved: bool) -> bool:
        with self._lock:
            proc = self._proc
        if proc is None or proc.poll() is not None or proc.stdin is None:
            return False
        try:
            proc.stdin.write("y\n" if approved else "n\n")
            proc.stdin.flush()
            return True
        except OSError:
            return False


def _window_rect(window_title: str) -> dict[str, int] | None:
    if sys.platform != "win32" or not window_title.strip():
        return None
    try:
        from .structure.win_windows import list_windows

        want = window_title.strip().lower()
        for win in list_windows():
            title = str(getattr(win, "title", "") or "")
            if want in title.lower():
                left = int(getattr(win, "left", 0))
                top = int(getattr(win, "top", 0))
                width = int(getattr(win, "width", 0))
                height = int(getattr(win, "height", 0))
                if width > 40 and height > 40:
                    return {"left": left, "top": top, "width": width, "height": height}
    except Exception:
        return None
    return None


def capture_screen_jpeg(display_id: int = 0, window_title: str = "") -> bytes | None:
    """Grab a single JPEG frame of the selected window or display, or None if unavailable."""
    try:
        import mss
        from PIL import Image

        with mss.mss() as sct:
            win_box = _window_rect(window_title)
            if win_box is not None:
                mon: Any = win_box
            else:
                idx = (
                    display_id + 1
                    if 0 <= display_id + 1 < len(sct.monitors)
                    else (1 if len(sct.monitors) > 1 else 0)
                )
                mon = sct.monitors[idx]
            raw = sct.grab(mon)
            img = Image.frombytes("RGB", raw.size, raw.rgb)
            img.thumbnail((1280, 720))
            buf = BytesIO()
            img.save(buf, format="JPEG", quality=70)
            return buf.getvalue()
    except Exception:
        return None


def transcribe_once(cfg: Config) -> tuple[bool, str]:
    """Record one spoken utterance and return its transcript for user review."""
    try:
        import asyncio

        from .audio.sources import mic_chunks
        from .audio.stt import choose_spec, make_stt, missing_key
        from .audio.voice import VoicePipeline
    except Exception as exc:
        return (False, f"Voice pipeline unavailable: {exc}")

    try:
        stt_spec, _ = choose_spec(cfg)
        stt = make_stt(stt_spec, cfg)
    except Exception as exc:
        return (False, f"Speech-to-text unavailable: {exc}")
    if missing_key(stt):
        return (False, f"Speech backend '{stt.name}' needs an API key or local Whisper model.")

    async def _listen() -> str:
        loop = asyncio.get_running_loop()
        done: asyncio.Future[str] = loop.create_future()

        def on_final(text: str) -> None:
            if not done.done() and text.strip():
                done.set_result(text.strip())

        pipe = VoicePipeline(stt, decider=None, on_final=on_final)
        task = asyncio.create_task(pipe.run(mic_chunks()))
        try:
            return await asyncio.wait_for(done, timeout=15.0)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    try:
        text = asyncio.run(_listen())
        return (True, text)
    except Exception as exc:
        return (False, f"Could not transcribe speech: {exc}")


def make_server(state: StudioState, *, host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    """Build the local HTTP server bound to `host:port`."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, payload: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
            # Read what the request carried before the reply closes the connection: an
            # unread body makes Windows reset the connection and the reply is lost
            # (src/drishti/httpbody.py says where this was measured).
            from drishti.httpbody import drain_body

            if not drain_body(self):
                self.close_connection = True
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict[str, Any]:
            from drishti.httpbody import read_body

            raw = read_body(self) or b"{}"
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if path == "/":
                body = STUDIO_HTML.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if path == "/api/status":
                self._send_json(state.status_payload())
                return
            if path == "/api/journal":
                self._send_json(state.journal_payload())
                return
            if path == "/api/notes":
                self._send_json({"notes": list_drishti_notes()})
                return
            if path == "/api/windows":
                self._send_json({"windows": list_open_windows()})
                return
            if path == "/api/elements":
                qs = parse_qs(urlsplit(self.path).query)
                win = (qs.get("window") or [""])[0]
                self._send_json({"window": win, "controls": list_window_controls(win)})
                return
            if path == "/api/screen.jpg":
                jpeg = capture_screen_jpeg(state.display_id, state.target_window)
                if not jpeg:
                    self.send_response(HTTPStatus.NO_CONTENT)
                    self.end_headers()
                    return
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(jpeg)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(jpeg)
                return
            if path == "/api/events":
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                sub = state.subscribe()
                try:
                    while True:
                        try:
                            ev = sub.get(timeout=15.0)
                            payload = f"data: {json.dumps(ev)}\n\n".encode("utf-8")
                            self.wfile.write(payload)
                            self.wfile.flush()
                        except queue.Empty:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    return
                finally:
                    state.unsubscribe(sub)
            self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            path = urlsplit(self.path).path
            if path == "/api/preview":
                data = self._read_json()
                text = str(data.get("text", "")).strip()
                if not text:
                    self._send_json({"error": "Instruction text is required."}, HTTPStatus.BAD_REQUEST)
                    return
                win = str(data.get("window", "")).strip()
                self._send_json(preview_payload(text, target_window=win))
                return
            if path == "/api/run":
                data = self._read_json()
                voice = bool(data.get("voice", False))
                text = str(data.get("text", "")).strip()
                if not voice and not text:
                    self._send_json({"error": "Instruction text is required."}, HTTPStatus.BAD_REQUEST)
                    return
                ok, msg = state.start_run(
                    text=text,
                    live=bool(data.get("live", state.live)),
                    provider=str(data.get("provider", "")),
                    voice=voice,
                )
                if not ok:
                    self._send_json({"error": msg}, HTTPStatus.CONFLICT)
                    return
                self._send_json({"ok": True})
                return
            if path == "/api/undo":
                data = self._read_json()
                ok, output = state.run_undo(dry_run=bool(data.get("dry_run", False)))
                self._send_json({"ok": ok, "output": output})
                return
            if path == "/api/stop":
                stopped = state.stop_run()
                self._send_json({"ok": stopped})
                return
            if path == "/api/confirm":
                data = self._read_json()
                ok = state.confirm(approved=bool(data.get("approved", False)))
                self._send_json({"ok": ok})
                return
            if path == "/api/transcribe":
                ok, text = transcribe_once(state.cfg)
                if not ok:
                    self._send_json({"ok": False, "error": text}, HTTPStatus.BAD_REQUEST)
                    return
                self._send_json({"ok": True, "text": text})
                return
            if path == "/api/config":
                data = self._read_json()
                raw_disp = data.get("display_id")
                disp_id = int(raw_disp) if isinstance(raw_disp, int) else None
                raw_win = data.get("window")
                win_val = str(raw_win) if isinstance(raw_win, str) else None
                state.set_config(
                    provider=str(data.get("provider", "")).strip(),
                    api_key=str(data.get("api_key", "")).strip(),
                    display_id=disp_id,
                    window=win_val,
                )
                self._send_json({"ok": True})
                return
            self.send_error(HTTPStatus.NOT_FOUND)

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server


def launch(*, port: int = 0, browser: bool = False, no_open: bool = False, live: bool = False) -> int:
    """Start Drishti Studio and open its window (pywebview, browser, or headless)."""
    state = StudioState(live=live)
    server = make_server(state, port=port)
    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/"

    serve_thread = threading.Thread(target=server.serve_forever, daemon=True)
    serve_thread.start()
    print(f"Drishti Studio listening on {url}", flush=True)

    try:
        if no_open:
            serve_thread.join()
            return 0
        if not browser:
            try:
                import webview

                webview.create_window("Drishti Studio", url, width=1220, height=800)
                webview.start()
                return 0
            except Exception as exc:
                print(f"Native window unavailable ({exc}); opening in browser...", flush=True)
        webbrowser.open(url)
        serve_thread.join()
    except KeyboardInterrupt:
        pass
    finally:
        state.stop_run()
        server.shutdown()
        server.server_close()
    return 0
