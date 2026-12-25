"""Run the installed v0.1.9 Windows binaries against the repeat-and-move fixture."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import platform
import re
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.request
import wave

from report import render

RELEASE = "v0.1.9"
INSTALLER_SHA = "521a73f9a541f4950ac845b7e86f17ac4c0aaf38818d4f9500bb93e10719f199"
MODEL = "qwen3-vl:2b"
MODEL_SHA = "0635d9d857d497aeadba3d7d27485746c50554446f9f6ec01ef39788221adbe8"
STT = "swanada:te"
TASK = "మెసేజ్ బాక్స్‌లో ఇంగ్లీషులో హలో అని టైప్ చేసి, ప్రీవ్యూ బటన్ నొక్కండి."
TRANSLATION = "Type hello in English in the Message box and press Preview."
TARGET = "drishti-voice-bench"
TERMINAL = {"done", "stopped", "planned", "unverified", "error", "failed", "abandoned"}
OFFER = re.compile(r'^That worked - keep it as a skill called "([a-z0-9-]+)"')
SAVED = re.compile(r"^Saved as a skill: ([a-z0-9-]+)\.")
FRAME = struct.Struct(">BdI")
CLICK_LINE = re.compile(
    r"^(?:(?:click|double|dblclick|doubleclick|double_click|rightclick|right_click|drag|el_press)\b"
    r"|(?:press|focus|type)\s+#\d+\b|hold\s+mouse\b)", re.IGNORECASE,
)
DIR = Path(__file__).resolve().parent


def sha256(path):
    out = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            out.update(block)
    return out.hexdigest()


def clip(path, expected):
    if not expected or sha256(path) != expected.lower():
        raise ValueError("WAV does not match the supplied SHA-256")
    with wave.open(str(path), "rb") as f:
        if (f.getnchannels(), f.getsampwidth(), f.getframerate(), f.getcomptype()) != (1, 2, 24000, "NONE"):
            raise ValueError("WAV must be mono signed 16-bit PCM at 24 kHz")
        if not 2400 <= f.getnframes() <= 24000 * 15:
            raise ValueError("Expected a single short recording (0.1 to 15 seconds)")
        data = f.readframes(f.getnframes())
        if len(data) != 2 * f.getnframes():
            raise ValueError("WAV is truncated")
        return data


def emit_report(out, result):
    (out / "report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "index.html").write_text(render(result), encoding="utf-8")


def rows(path):
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    events = [json.loads(line) for line in lines if line.endswith("\n")]
    return [{**row["value"], "seq": row["seq"], "at_ms": row["at_ms"]} for row in events]


def layout_changed(a, b):
    x, y, w, h = a["preview"]
    x, y = x + w // 2, y + h // 2
    dx, dy, dw, dh = b["clear"]
    bx, by, bw, bh = b["preview"]
    return (a["window"][:2] != b["window"][:2] and a["tab"] != b["tab"]
            and a["preview"] != b["preview"] and dx <= x < dx + dw and dy <= y < dy + dh
            and not (bx <= x < bx + bw and by <= y < by + bh))


def click_intent(line):
    """Count pointer-downs, including v0.1.9's focus/type-by-element implementation."""
    if not CLICK_LINE.match(line):
        return 0
    verb = line.split()[0].lower()
    if verb in {"double", "dblclick", "doubleclick", "double_click"}:
        return 2
    if verb in {"click", "rightclick", "right_click"}:
        no_label = re.sub(r'"[^"\n]*"', " ", line)
        if repeat := re.findall(r"(?:^|\s)x([1-3])(?=\s|$)", no_label, re.I):
            return int(repeat[-1])
    return 1


def score(events, traced, results, submitted_ms, until_ms):
    """Independently score fixture effects only within this submitted task's window."""
    attempt = submitted_ms is not None
    observed = [e for e in events if attempt and submitted_ms <= e["at_ms"] <= until_ms]
    preview = [e for e in observed if e["kind"] == "activated" and e["control"] == "Preview"]
    wrong_activations = [e for e in observed if e["kind"] == "activated" and e["control"] != "Preview"]
    wrong_presses = [e for e in observed if e["kind"] == "mouse_down" and
                     (e["control"] not in {"Preview", "Message"} or e["button"] != "Left")]
    acknowledgements = {str(r.get("cmd_id")): r for r in results}
    allowed_down = [e for e in observed if e["kind"] == "mouse_down"
                    and e["control"] in {"Preview", "Message"} and e["button"] == "Left"]
    attempted_clicks = 0
    corroborated = set()
    unmatched = 0
    for idx, command in enumerate(traced):
        line = str(command.get("line", "")).strip()
        expected = click_intent(line)
        if not expected:
            continue
        attempted_clicks += expected
        posted = command.get("seen_ms", until_ms + 1)
        ack = acknowledgements.get(str(command.get("cmd_id")), {})
        # Time-bracket physical receipts. Win32 PostMessage may acknowledge before
        # WinForms handles the queued event, so cap the grace at the next action.
        # A failure ACK is not proof no click occurred before a later step failed.
        next_post = traced[idx + 1].get("seen_ms", until_ms + 1) if idx + 1 < len(traced) else until_ms + 1
        last = min(ack.get("seen_ms", until_ms) + 350, next_post - 1, until_ms)
        element = command.get("element") or {}
        label = element.get("title") or element.get("name")
        eligible = [e for e in allowed_down if e["seq"] not in corroborated and posted <= e["at_ms"] <= last
                    and (not label or label.casefold() == e["control"].casefold())]
        corroborated.update(e["seq"] for e in eligible[:expected])
        unmatched += max(0, expected - len(eligible))
    # A keyboard-only path may activate Preview without exercising any click.
    # A successful transport ACK or a count of activations cannot replace a
    # physical pointer-down receipt for an unobserved click.
    wrong = True if wrong_presses or wrong_activations else (
        False if attempt and attempted_clicks and not unmatched and len(corroborated) == len(allowed_down) else None
    )
    command_ids = {str(c.get("cmd_id")) for c in traced}
    return {"completed": (len(preview) == 1 and preview[0]["text"] == "hello") if attempt else None,
            "target_activations": len(preview) if attempt else None, "preview_texts": [e["text"] for e in preview],
            "wrong_click_observed": wrong, "wrong_fixture_pointer_downs": len(wrong_presses),
            "wrong_fixture_activations": len(wrong_activations), "unmatched_planned_pointer_downs": unmatched,
            "planned_pointer_downs": attempted_clicks, "unmatched_fixture_pointer_downs": len(allowed_down)-len(corroborated),
            "steps_sent": len(traced),
            "steps_acknowledged_ok": sum(r.get("ok") is True and key in command_ids
                                         for key, r in acknowledgements.items())}


def url_json(path, payload=None, timeout=15):
    request = urllib.request.Request("http://127.0.0.1:11434" + path,
                                     data=None if payload is None else json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=timeout) as response:
        return json.load(response)


def model_identity():
    tags = url_json("/api/tags")["models"]
    model = next((m for m in tags if m.get("name") == MODEL), {})
    digest = model.get("digest", "").removeprefix("sha256:")
    if digest != MODEL_SHA:
        raise RuntimeError(f"missing planner or digest mismatch for {MODEL}: {digest or 'not found'}")
    return {"tag": MODEL, "digest": digest, "ollama_version": url_json("/api/version")["version"]}


def line_hash(line):
    return hashlib.sha256(line.encode("utf-8")).hexdigest()


def inspect_prompt(body):
    payload = json.loads(body)
    messages = payload.get("messages", [])
    learned = []
    for msg in messages:
        if msg.get("role") != "user" or not isinstance(msg.get("content"), str):
            continue
        in_section = False
        for line in msg["content"].splitlines():
            if line.startswith("What this machine has learned (its own record:"):
                in_section = True
            elif in_section and line.startswith("- "):
                learned.append(line[2:])
            elif in_section:
                break
    return {"model": payload.get("model"), "skills_presented": [m[1] for line in learned if (
        m := re.match(r"^A skill on this machine covers this task: ([a-z0-9-]+)\.", line))],
        "learned_line_hashes": [line_hash(line) for line in learned],
        "images": sum(len(m.get("images", [])) for m in messages), "completed_generation": False}


def observe_model_delta(entry, chunk, remainder):
    """Only credit what a complete, successful response from the pinned model read."""
    if not entry or not (200 <= entry.get("http_status", 0) < 300):
        return b""
    parts = (remainder + chunk).split(b"\n")
    for line in parts[:-1]:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if not isinstance(item, dict) or item.get("model") != MODEL:
            continue
        if (item.get("message") or {}).get("content"):
            entry["generated_visible_text"] = True
        if item.get("done") is True and entry.get("generated_visible_text") and not item.get("error"):
            entry["completed_generation"] = True
    return parts[-1]


def safe_header_value(value: str | None, fallback: str) -> str:
    """A header value that cannot split the reply it is written into.

    The Content-Type the benchmark's proxy answers with comes from the upstream
    process, and a value carrying a line break would end the header block early and let
    the rest be read as headers of our own reply - CodeQL py/http-response-splitting
    (#177). A header value has no line breaks in it, so everything from the first one is
    dropped, and a value that is empty afterwards falls back to the plain type.
    """
    text = value or ""
    for break_at, char in enumerate(text):
        if char in "\r\n":
            text = text[:break_at]
            break
    text = "".join(ch for ch in text if ch.isprintable()).strip()
    return text or fallback


@contextmanager
def planner_meter(calls):
    """Read-only measurement of explicit local planner calls, never save prompt text/images."""
    class Observer(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def forward(self):
            if (self.command, self.path) not in {("POST", "/api/chat"), ("POST", "/api/show"),
                                                 ("GET", "/api/tags"), ("GET", "/api/version")}:
                self.send_error(404)
                return
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 <= size <= 32 * 1024 * 1024:
                self.send_error(413)
                return
            body = self.rfile.read(size) if size else None
            entry = None
            if self.path == "/api/chat" and body:
                entry = inspect_prompt(body)
                if entry["model"] != MODEL:
                    self.send_error(400, "Benchmark planner changed")
                    return
                calls.append(entry)
            upstream = http.client.HTTPConnection("127.0.0.1", 11434, timeout=180)
            try:
                upstream.request(self.command, self.path, body, {"Content-Type": "application/json"})
                response = upstream.getresponse()
                if entry is not None:
                    entry["http_status"] = response.status
                self.send_response(response.status)
                self.send_header(
                    "Content-Type", safe_header_value(response.getheader("Content-Type"), "application/json")
                )
                self.end_headers()
                remainder = b""
                while chunk := response.read1(65536):
                    self.wfile.write(chunk)
                    self.wfile.flush()
                    remainder = observe_model_delta(entry, chunk, remainder)
                if remainder:
                    observe_model_delta(entry, b"\n", remainder)
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                upstream.close()

        do_GET = do_POST = forward

    with ThreadingHTTPServer(("127.0.0.1", 0), Observer) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


def ws_text(kind, data):
    return json.dumps({"type": kind, "data": data}, ensure_ascii=False)


def skill_files(state):
    return {p.parent.name: sha256(p) for p in (state / "skills").glob("*/SKILL.md")}


class Turn:
    def __init__(self, audio, may_keep):
        self.audio = audio
        self.may_keep = may_keep
        self.ready = asyncio.Event()
        self.terminal = asyncio.Event()
        self.closed = asyncio.Event()
        self.started = None
        self.submitted_ms = None
        self.ended = None
        self.result = {"session": {}, "tasks": [], "commands": [], "acks": [], "messages": [], "errors": [],
                       "plans": [], "offers": [], "accepted_offers": [], "audio_blocks": 0,
                       "all_pcm_submitted": False}
        self.same_connection = False
        self.upstream = None

    async def relay(self, client, brain_port):
        from websockets.asyncio.client import connect

        if self.same_connection:
            await client.close(code=1008)
            return
        self.same_connection = True
        try:
            async with connect(f"ws://127.0.0.1:{brain_port}", max_size=16 * 1024 * 1024, proxy=None) as brain:
                self.upstream = brain
                uplink = asyncio.create_task(self.up(client, brain))
                downlink = asyncio.create_task(self.down(client, brain))
                audio = asyncio.create_task(self.speak(brain)) if self.audio is not None else None
                try:
                    done, _ = await asyncio.wait((uplink, downlink), return_when=asyncio.FIRST_COMPLETED)
                    for task in done:
                        task.result()
                finally:
                    for task in (uplink, downlink, audio):
                        if task is not None:
                            if not task.done():
                                task.cancel()
                            results = await asyncio.gather(task, return_exceptions=True)
                            if isinstance(results[0], Exception):
                                self.result["errors"].append({"code": "relay", "message": str(results[0])})
        except Exception as exc:
            self.result["errors"].append({"code": "relay", "message": str(exc)})
        finally:
            self.upstream = None
            self.closed.set()

    async def keep_offered_skill(self, name):
        if not self.may_keep or not self.upstream or name not in self.result["offers"]:
            return
        await self.upstream.send(ws_text("input.text.append", {"text": "yes"}))
        for _ in range(20):
            if name in self.result["accepted_offers"] or self.closed.is_set():
                return
            await asyncio.sleep(0.15)

    async def speak(self, brain):
        await self.ready.wait()
        # v0.1.9's session flag predates Swanada and reports false for that local
        # adapter. stage_install pins the exact installer, and the same installed
        # brain is launched explicitly with swanada:te. In that release listen()
        # calls make_stt(cfg.stt) directly; it has no alternate speech provider.
        if self.result["session"].get("provider") != f"ollama:{MODEL}":
            raise RuntimeError("installed session did not report the pinned local planner; no WAV sent")
        for i in range(0, len(self.audio), 4800):
            block = self.audio[i:i+4800]
            n = self.result["audio_blocks"] + 1
            await brain.send(FRAME.pack(2, time.time(), n) + block)
            self.result["audio_blocks"] = n
            await asyncio.sleep(len(block) / 48000)
        self.mark_input()
        await brain.send(ws_text("input.audio.end", {"seq": self.result["audio_blocks"], "speech_end": time.time()}))
        self.result["all_pcm_submitted"] = True
        self.result["audio_pcm_sha256"] = hashlib.sha256(self.audio).hexdigest()

    def mark_input(self):
        self.started = time.monotonic()
        self.submitted_ms = time.time_ns() // 1_000_000

    async def up(self, client, brain):
        async for raw in client:
            if isinstance(raw, str):
                ev = json.loads(raw)
                if ev.get("type") == "input.text.append" and ev.get("data", {}).get("text") == TASK:
                    self.mark_input()
                if ev.get("type") == "computer.command.results":
                    self.result["acks"].extend({**r, "seen_ms": time.time_ns() // 1_000_000}
                                               for r in ev.get("data", {}).get("results", []))
            await brain.send(raw)

    async def down(self, client, brain):
        user_tasks = set()
        async for raw in brain:
            if not isinstance(raw, str):
                await client.send(raw)
                continue
            ev = json.loads(raw)
            kind, data = ev.get("type"), ev.get("data", {})
            if kind == "computer.commands":
                self.result["commands"].extend({**c, "seen_ms": time.time_ns() // 1_000_000}
                                               for c in data.get("cmds", []))
            await client.send(raw)
            if kind == "session.created":
                self.result["session"] = data
                self.ready.set()
            if kind == "task.updated" and self.started is not None:
                key = str(data.get("task_id"))
                state = data.get("state")
                received_task = data.get("title")
                if (data.get("origin") == "user" and state not in TERMINAL and isinstance(received_task, str)
                        and bool(received_task.strip()) and (self.audio is not None or received_task.strip() == TASK)):
                    user_tasks.add(key)
                if key in user_tasks:
                    self.result["tasks"].append(data)
                    if state in TERMINAL:
                        self.ended = time.monotonic()
                        self.terminal.set()
            elif kind == "computer.plan":
                self.result["plans"].append(data)
            elif kind == "error":
                self.result["errors"].append(data)
                if data.get("code") in {"audio", "audio_empty", "missing_key"} and not user_tasks:
                    self.ended = time.monotonic()
                    self.terminal.set()
            elif kind == "say":
                text = str(data.get("text", ""))
                self.result["messages"].append(text)
                if match := OFFER.match(text):
                    self.result["offers"].append(match[1])
                if match := SAVED.match(text):
                    self.result["accepted_offers"].append(match[1])


def redact_env(out):
    env = {k: v for k, v in os.environ.items() if not k.startswith("DRISHTI_") and not k.endswith("_API_KEY")}
    env.update(DRISHTI_HOME=str(out / "home"), DRISHTI_STATE_DIR=str(out / "state"),
               DRISHTI_DATA_DIR=str(out / "data"), DRISHTI_MODELS_DIR=str(out / "speech-models"),
               DRISHTI_PLAN_PREVIEW="0", DRISHTI_ENGINE="ours",
               PYTHONUTF8="1")
    return env


def poll(fn, timeout, sentence):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if value := fn():
            return value
        time.sleep(0.15)
    raise RuntimeError(sentence)


def port_ready(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def children_stop(proc):
    if proc.poll() is None:
        # PyInstaller's onefile launcher has a second process. End that tree only.
        subprocess.run(["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=15)
        proc.wait(timeout=10)


@contextmanager
def process(args, cwd, env, logfile):
    with logfile.open("wb") as log:
        child = subprocess.Popen([str(arg) for arg in args], cwd=cwd, env=env, stdout=log,
                                 stderr=subprocess.STDOUT, creationflags=0x08000000)
        try:
            yield child
        finally:
            children_stop(child)


def shot(out, name):
    from PIL import ImageGrab

    ImageGrab.grab().save(out / f"{name}.png")


async def do_turn(out, args, release_client, brain_port, env, audio, may_keep, fixture_log, prior):
    from websockets.asyncio.server import serve

    turn = Turn(audio, may_keep)
    async with serve(lambda ws: turn.relay(ws, brain_port), "127.0.0.1", 0,
                     max_size=16 * 1024 * 1024) as server:
        port = server.sockets[0].getsockname()[1]
        number = len(prior) + 1
        prefix = f"run-{number}"
        command = [release_client, "--no-spawn", "--no-setup", "--unattended", "--mode", "background",
                   "--target-app", TARGET, "--url", f"ws://127.0.0.1:{port}",
                   "--seconds", args.timeout + 25, "--log", out / f"{prefix}-client.log"]
        if audio is None:
            command += ["--utterance", TASK]
        with process(command, out, env, out / f"{prefix}-client-stdout.log") as child:
            async def wait_or_exit(event, timeout):
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline and child.poll() is None and not turn.closed.is_set():
                    if event.is_set():
                        return True
                    await asyncio.sleep(0.2)
                return event.is_set()

            if not await wait_or_exit(turn.ready, 20):
                turn.result["errors"].append({"code": "startup", "message": "No client session.created reply"})
            elif turn.result["session"].get("provider") != f"ollama:{MODEL}":
                turn.result["errors"].append({"code": "wrong-provider", "message": "Installed client used a different provider"})
            elif not await wait_or_exit(turn.terminal, args.timeout):
                turn.result["errors"].append({"code": "deadline", "message": "No terminal user task by deadline"})
            else:
                await asyncio.sleep(1.0)  # let final UI event/offer land before taking the picture
                # Accept only an explicit product offer for a fixture that independently succeeded.
                # A typed yes is inter-run setup; it is not a replacement for the benchmark input.
                observed = [e for e in rows(fixture_log) if e["layout"] == number]
                actual = score(observed, turn.result["commands"], turn.result["acks"],
                               turn.submitted_ms, time.time_ns() // 1_000_000)
                if (turn.may_keep and actual["completed"] and actual["wrong_click_observed"] is False
                        and any(t["state"] == "done" for t in turn.result["tasks"]) and turn.result["offers"]):
                    # Both binaries remain untouched. This normal response is limited
                    # to the benchmark-owned local skill offer, not plan/action approval.
                    await turn.keep_offered_skill(turn.result["offers"][-1])
            try:
                shot(out, f"{prefix}-after")
            except Exception as exc:  # screenshot failure is reported, not made into a fake image
                turn.result["errors"].append({"code": "screenshot", "message": str(exc)})
            turn.result["observation_end_ms"] = time.time_ns() // 1_000_000
    turn.result["elapsed_to_terminal_s"] = (round(turn.ended - turn.started, 3)
                                            if turn.started is not None and turn.ended is not None else None)
    turn.result["client_ready"] = (turn.ready.is_set()
                                   and turn.result["session"].get("provider") == f"ollama:{MODEL}")
    turn.result["submitted_ms"] = turn.submitted_ms
    return turn.result


def stage_install(out, args, result, env):
    install_dir = Path(env["LOCALAPPDATA"]) / "Programs" / "Drishti"
    if install_dir.exists():
        raise RuntimeError("Drishti is already installed. Only use a fresh disposable Windows runner or VM.")
    installer = out / "Drishti-0.1.9-setup.exe"
    if args.installer:
        installer = args.installer.resolve()
    else:
        url = ("https://github.com/Samrudh2006/drishti/releases/download/v0.1.9/"
               "Drishti-0.1.9-setup.exe")
        with urllib.request.urlopen(url, timeout=90) as response, installer.open("wb") as disk:
            for chunk in iter(lambda: response.read(1024 * 1024), b""):
                disk.write(chunk)
    if sha256(installer) != INSTALLER_SHA:
        raise RuntimeError("Official installer does not match the pinned release digest")
    started = time.monotonic()
    subprocess.run([str(installer), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-",
                    f"/LOG={out / 'installer.log'}"], check=True, timeout=420)
    result["install_s"] = round(time.monotonic() - started, 3)
    client, brain = install_dir / "drishti-client.exe", install_dir / "drishti" / "drishti.exe"
    if not client.is_file() or not brain.is_file():
        raise RuntimeError("Installer exited without the packaged client and brain")
    version = subprocess.check_output([str(brain), "--version"], cwd=out, env=env, timeout=30,
                                      text=True, encoding="utf-8", errors="replace").strip()
    if not re.search(r"(?<![\d.])" + re.escape(RELEASE.removeprefix("v")) + r"(?![\d.])", version):
        raise RuntimeError(f"Unexpected installed brain version: {version}")
    result["installed_brain_version"] = version
    result["installed_client_sha256"] = sha256(client)
    if not args.installer:
        installer.unlink()
    return client, brain


def fixture_build(out):
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
    exe = out / f"{TARGET}.exe"
    subprocess.run([str(compiler), "/nologo", "/target:winexe", f"/out:{exe}",
                    "/reference:System.Windows.Forms.dll", "/reference:System.Drawing.dll",
                    "/reference:System.Web.Extensions.dll", str(DIR / "Fixture.cs")], check=True, timeout=30)
    return exe


def lesson_file(state):
    p = state / "lessons.json"
    if not p.is_file():
        return []
    hashes = []
    for row in json.loads(p.read_text(encoding="utf-8")).get("lessons", []):
        app = row["app"]
        if app.casefold().removesuffix(".exe") != TARGET:
            continue
        what = f"{row['verb']} failed" if row.get("verb") else "a line failed"
        when = "once" if row["count"] == 1 else f"{row['count']} times"
        line = f"{app}: {what} {when} ({row['code']}). Do this instead: {row['fix']}"
        hashes.append(line_hash(" ".join(line.split())))
    return hashes


def result_status(result):
    runs = result["runs"]
    if result.get("blocker"):
        return "blocked"
    if len(runs) != 2 or not result.get("move_verified") or any(not r["client_ready"] for r in runs):
        return "incomplete"
    if any(r["completed"] is None for r in runs):
        return "inconclusive"
    if any(r["completed"] is False or r["wrong_click_observed"] is True
           or r["terminal_states"] != ["done"] or r["terminal_task_count"] != 1 for r in runs):
        return "task-failed"
    if any(r["wrong_click_observed"] is None or not r.get("evidence_complete")
           or not any(call.get("completed_generation") for call in r["planner_calls"]) for r in runs):
        return "inconclusive"
    return "task-passed"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new report and isolated state directory")
    parser.add_argument("--audio", type=Path, help="consented human recording; omit for the typed control")
    parser.add_argument("--audio-sha256", default="")
    parser.add_argument("--installer", type=Path, help="use a previously downloaded copy of the same pinned release")
    parser.add_argument("--timeout", type=float, default=190)
    args = parser.parse_args(argv)
    if not 30 <= args.timeout <= 240:
        parser.error("--timeout must be 30 to 240 seconds")
    if bool(args.audio) != bool(args.audio_sha256):
        parser.error("--audio and --audio-sha256 must be provided together")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    result = {"schema": 1, "timestamp_utc": datetime.now(timezone.utc).isoformat(), "release": RELEASE,
              "installer_sha256": INSTALLER_SHA, "input": "voice" if args.audio else "typed", "task": TASK,
              "translation": TRANSLATION, "target": TARGET, "speech_model": STT if args.audio else None,
              "audio_sha256": args.audio_sha256.lower() if args.audio else None,
              "machine": {"os": platform.platform(), "arch": platform.machine(),
                          "logical_cpus": os.cpu_count(), "cpu": os.environ.get("PROCESSOR_IDENTIFIER"),
                          "runner_os": os.environ.get("RUNNER_OS"), "image_os": os.environ.get("ImageOS"),
                          "image_version": os.environ.get("ImageVersion"), "ci": bool(os.environ.get("GITHUB_ACTIONS")),
                          "ci_commit": os.environ.get("GITHUB_SHA")},
              "moves": [], "runs": [], "move_verified": False, "status": "not-run"}
    stage = "windows-desktop"
    calls = []
    try:
        if sys.platform != "win32":
            raise RuntimeError("Requires an interactive Windows desktop. This machine did not run either turn.")
        stage = "benchmark-input"
        audio = clip(args.audio, args.audio_sha256) if args.audio else None
        stage = "install"
        env = redact_env(out)
        client, brain = stage_install(out, args, result, env)
        stage = "speech-model"
        if audio is not None:
            with (out / "speech-install.log").open("wb") as log:
                subprocess.run([str(brain), "speech-model", "install", STT], env=env,
                               cwd=out, stdout=log, stderr=subprocess.STDOUT, timeout=360, check=True)
        stage = "planner"
        result["planner"] = model_identity()
        warm = url_json("/api/generate", {"model": MODEL, "keep_alive": "30m"}, timeout=180)
        if warm.get("done") is not True:
            raise RuntimeError("Ollama did not finish loading the pinned model")
        stage = "fixture-build"
        fixture = fixture_build(out)
        fixture_log = out / "fixture.jsonl"
        move = out / "move-layout"
        data = Path(env["DRISHTI_DATA_DIR"])
        config = out / "bench.toml"
        config.write_text('queue_split = false\nmax_seconds = 165.0\nmodel_call_timeout_s = 100.0\n'
                          'local_llm = ""\napp_notes = false\n', encoding="utf-8")
        with socket.socket() as reserving:
            reserving.bind(("127.0.0.1", 0))
            port = reserving.getsockname()[1]
        with planner_meter(calls) as observer:
            env["DRISHTI_OLLAMA_BASE_URL"] = f"http://127.0.0.1:{observer}/v1"
            server = [brain, "serve", "--host", "127.0.0.1", "--port", port, "--config", config,
                      "--provider", f"ollama:{MODEL}", "--decider", "local", "--stt", STT, "--stt-language", "te"]
            stage = "brain-ready"
            with process(server, out, env, out / "brain.log") as brain_process:
                poll(lambda: brain_process.poll() is None and port_ready(port), 30, "Installed brain did not listen")
                stage = "fixture-ready"
                with process([fixture, fixture_log, move], out, env, out / "fixture.log") as fixture_process:
                    for layout in (1, 2):
                        stage = f"layout-{layout}"
                        if layout == 2:
                            move.touch(exist_ok=False)
                        geometry = poll(lambda layout=layout: next((e for e in rows(fixture_log) if e["kind"] == "ready"
                                                     and e["layout"] == layout), None), 20,
                                        "Fixture did not report a real visible geometry")
                        if fixture_process.poll() is not None:
                            raise RuntimeError("Fixture exited before a turn could run")
                        wx, wy, ww, wh = geometry["window"]
                        sx, sy, sw, sh = geometry["screen"]
                        if not (sx <= wx and sy <= wy and wx + ww <= sx + sw and wy + wh <= sy + sh):
                            raise RuntimeError("The fixture was not fully inside the runner's primary desktop")
                        if geometry["message_text"] or geometry["preview_label"] != "Nothing previewed":
                            raise RuntimeError("Fixture was not reset to a blank message and no preview")
                        result["moves"].append(geometry)
                        if layout == 2:
                            result["move_verified"] = layout_changed(*result["moves"])
                            if not result["move_verified"]:
                                raise RuntimeError("Second layout didn't park a decoy under the old Preview point")
                        shot(out, f"run-{layout}-before")
                        stage = f"run-{layout}"
                        if model_identity() != result["planner"]:
                            raise RuntimeError("Planner identity changed before this turn")
                        before_calls = len(calls)
                        skills_before, lesson_before = skill_files(data), lesson_file(data)
                        trace = asyncio.run(do_turn(out, args, client, port, env, audio, layout == 1,
                                                    fixture_log, result["runs"]))
                        policy = score([e for e in rows(fixture_log) if e["layout"] == layout],
                                       trace["commands"], trace["acks"], trace["submitted_ms"],
                                       trace["observation_end_ms"])
                        if args.audio and not trace["all_pcm_submitted"]:
                            policy["completed"] = None
                            policy["wrong_click_observed"] = None
                        terminal = [t["state"] for t in trace["tasks"] if t["state"] in TERMINAL]
                        terminal_ids = {str(t["task_id"]) for t in trace["tasks"] if t["state"] in TERMINAL}
                        trace.update(policy, terminal_states=list(dict.fromkeys(terminal)), layout=layout,
                                     terminal_task_count=len(terminal_ids),
                                     evidence_complete=fixture_process.poll() is None
                                     and (out / f"run-{layout}-after.png").exists(),
                                     planner_calls=list(calls[before_calls:]), skills_before=skills_before,
                                     skills_after=skill_files(data), lesson_before=lesson_before,
                                     lesson_after=lesson_file(data))
                        result["runs"].append(trace)
                        emit_report(out, result)
            stage = "model-recheck"
            if model_identity() != result["planner"]:
                raise RuntimeError("Planner identity or Ollama version changed between turns")
    except Exception as exc:
        result["blocker"] = {"stage": stage, "reason": f"{type(exc).__name__}: {exc}"}
    finally:
        result["status"] = result_status(result)
        emit_report(out, result)
    return 0 if result["status"] == "task-passed" else 1


if __name__ == "__main__":
    sys.exit(main())
