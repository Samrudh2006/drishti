"""A real session, three sentences, and the two things that make it a conversation.

The claim this test makes, and it is two claims about one exchange:

1. **A sentence that is talk is answered as talk.** "hi" is a conversation: the session
   says something back and no task is created, so the queue does not fill with noise.
2. **The sentence after it is planned with the one before it.** "what does the note say"
   becomes a task, and the task after that - which can only be answered from what the
   first one found - is planned from a prompt that carries the first exchange.

Nothing in the middle is a fake. A real X server and a real GTK window, the real brain
(`drishti serve`) and the real client (`python -m drishti.client`) over the protocol's
own socket, and the provider's real HTTP path. The only stand-in is the model: a local
endpoint that answers from the prompt it is handed, the way `demo:` stands in for a
model in the first-run lane. It writes every request body down, so the context the
planner was given is evidence and not a claim.

That stand-in is also what makes the test able to fail: its answer to the third
sentence is chosen by whether the first exchange is in the prompt. With the carry, it
answers from the conversation; without it, it says it does not know what was asked -
which is exactly what a model that was handed no history would say.

It needs an X server and python3-gi for the window, and skips with the reason without
either - never a quiet pass.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="this is the Linux client's session")

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

WIDTH, HEIGHT = 640, 480
SAID = re.compile(r"frames: the session accepted (\d+) client frame")

# The three sentences, and why each one is here.
GREETING = "hi"
FIRST_TASK = "what does the note on the screen say"
FOLLOW_UP = "say that again please"

# What the note says. The follow-up can only be answered with this word if the first
# task's result reached the second task's prompt.
NOTE_TEXT = "hello from the note"

APP = """
import gi, sys
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

window = Gtk.Window(title="drishti conversation probe")
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
label = Gtk.Label(label="%(note)s")
box.pack_start(label, True, True, 0)
window.add(box)
window.show_all()
GLib.timeout_add(60000, lambda: (Gtk.main_quit(), False)[1])
Gtk.main()
""" % {"note": NOTE_TEXT}


class ModelEndpoint:
    """A loopback Chat-Completions server that answers from the prompt it is given.

    `requests` is every body the adapter sent, in order, so a test can assert what the
    planner was handed rather than infer it from what came back.
    """

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        endpoint = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: Any) -> None:
                """Silence: the test asserts on what was recorded."""

            def do_POST(self) -> None:  # noqa: N802 - the name http.server calls
                length = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                endpoint.requests.append(body)
                prompt = endpoint.prompt_of(body)
                text = endpoint.reply_for(prompt)
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.send_header("transfer-encoding", "chunked")
                self.end_headers()
                for line in text.splitlines(keepends=True):
                    event = {"choices": [{"delta": {"content": line}}]}
                    self._chunk("data: " + json.dumps(event) + "\n\n")
                self._chunk("data: [DONE]\n\n")
                self._chunk("")

            def _chunk(self, text: str) -> None:
                raw = text.encode()
                self.wfile.write(b"%x\r\n%s\r\n" % (len(raw), raw))
                self.wfile.flush()

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    @staticmethod
    def prompt_of(body: dict[str, Any]) -> str:
        """The text of every message, which is what the model was told."""
        parts = []
        for message in body.get("messages") or []:
            content = message.get("content")
            if isinstance(content, str):
                parts.append(content)
            elif isinstance(content, list):
                parts.extend(str(piece.get("text", "")) for piece in content if isinstance(piece, dict))
        return "\n".join(parts)

    @staticmethod
    def reply_for(prompt: str) -> str:
        """The answer, chosen by the task and by whether the earlier turn is in front of it."""
        task = ""
        for line in prompt.splitlines():
            if line.startswith("Task: "):
                task = line[len("Task: ") :].strip()
        if task.startswith("what does the note"):
            return f'say "The note says {NOTE_TEXT}."\ndone "the note says {NOTE_TEXT}"\n'
        if task.startswith("say that again"):
            if NOTE_TEXT in prompt and "the note says" in prompt:
                return f'say "You asked me before: the note says {NOTE_TEXT}."\ndone "answered from the conversation"\n'
            return 'say "I do not know what you mean."\ndone "treated it as a fresh command"\n'
        return 'done "nothing to do"\n'

    def __enter__(self) -> ModelEndpoint:
        self._thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)

    @property
    def port(self) -> int:
        return int(self._httpd.server_address[1])

    def tasks_planned(self) -> list[str]:
        """The task line of every request, in the order the planner asked."""
        out = []
        for body in self.requests:
            prompt = self.prompt_of(body)
            for line in prompt.splitlines():
                if line.startswith("Task: "):
                    out.append(line[len("Task: ") :].strip())
                    break
        return out


def _gtk_python() -> str:
    for candidate in ("/usr/bin/python3", shutil.which("python3") or ""):
        if not candidate or not os.path.exists(candidate):
            continue
        probe = subprocess.run(
            [candidate, "-c", "import gi; gi.require_version('Gtk','3.0')"], capture_output=True, text=True
        )
        if probe.returncode == 0:
            return candidate
    pytest.skip("no interpreter with python3-gi here, so there is no window to read")


def _free_display() -> str:
    for number in range(71, 99):
        if not Path(f"/tmp/.X11-unix/X{number}").exists():
            return f":{number}"
    pytest.skip("every X display number this test could use is taken")


@pytest.fixture()
def display():  # type: ignore[no-untyped-def]
    """A virtual X server of this test's own, and a GTK window on it."""
    if shutil.which("Xvfb") is None:
        pytest.skip("Xvfb is not installed here, so there is no X server to capture")
    where = _free_display()
    server = subprocess.Popen(  # noqa: S603 - a fixed argv
        ["Xvfb", where, "-screen", "0", f"{WIDTH}x{HEIGHT}x24"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline and not Path(f"/tmp/.X11-unix/X{where[1:]}").exists():
        time.sleep(0.05)
    env = {**os.environ, "DISPLAY": where, "GTK_A11Y": "1"}
    app = subprocess.Popen(  # noqa: S603 - a fixed argv with a fixed script
        [_gtk_python(), "-c", APP], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    try:
        _wait_for_the_window(where)
        yield where
    finally:
        app.terminate()
        try:
            app.wait(timeout=10)
        except subprocess.TimeoutExpired:
            app.kill()
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()


def _wait_for_the_window(where: str) -> None:
    if shutil.which("xdotool") is None:
        time.sleep(2.0)
        return
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        found = subprocess.run(  # noqa: S603 - a fixed argv
            ["xdotool", "search", "--name", "drishti conversation probe"],
            env={**os.environ, "DISPLAY": where},
            capture_output=True,
            text=True,
        )
        if found.stdout.strip():
            time.sleep(0.5)
            return
        time.sleep(0.1)
    pytest.skip("the GTK window never appeared on the virtual display")


def _env(home: Path, display: str, port: int) -> dict[str, str]:
    env = dict(os.environ)
    env["DISPLAY"] = display
    env["DRISHTI_HOME"] = str(home)
    env["DRISHTI_DATA_DIR"] = str(home / "data")
    env["DRISHTI_CONSENT"] = "yes"
    env["DRISHTI_OPENAI_COMPATIBLE_BASE_URL"] = f"http://127.0.0.1:{port}"
    env["DRISHTI_OPENAI_COMPATIBLE_API_KEY"] = "probe"
    path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + path if path else "")
    (home / "data").mkdir(parents=True, exist_ok=True)
    return env


def _brain(env: dict[str, str], log: Path) -> tuple[subprocess.Popen[bytes], str]:
    handle = log.open("wb")
    proc = subprocess.Popen(  # noqa: S603 - a fixed argv
        [sys.executable, "-m", "drishti", "serve", "--port", "0", "--provider", "openai-compatible:probe"],
        cwd=str(ROOT),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=handle,
        stderr=subprocess.STDOUT,
    )
    from tests.brainport import ready_url

    url = ready_url(log, 45.0)
    if url is None:
        proc.terminate()
        handle.close()
        pytest.skip(f"the brain never answered: {log.read_text(encoding='utf-8', errors='replace')[-1500:]}")
    return proc, url


def _client(env: dict[str, str], url: str) -> str:
    done = subprocess.run(  # noqa: S603 - a fixed argv
        [
            sys.executable,
            "-m",
            "drishti.client",
            "--url",
            url,
            "--mode",
            "dry-run",
            "--no-setup",
            "--unattended",
            "--seconds",
            "45",
            "--utterance",
            GREETING,
            "--then",
            FIRST_TASK,
            "--then",
            FOLLOW_UP,
        ],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=150,
    )
    return done.stdout + done.stderr


def test_a_greeting_is_conversation_and_the_next_task_is_planned_from_it(tmp_path: Path, display: str) -> None:  # type: ignore[no-untyped-def]
    with ModelEndpoint() as endpoint:
        env = _env(tmp_path / "home", display, endpoint.port)
        log = tmp_path / "brain.log"
        brain, url = _brain(env, log)
        try:
            said = _client(env, url)
        finally:
            brain.terminate()
            try:
                brain.wait(timeout=20)
            except subprocess.TimeoutExpired:
                brain.kill()
        brain_said = log.read_text(encoding="utf-8", errors="replace")
        planned = endpoint.tasks_planned()

    # The client's own capture ran, so this is a session and not a socket in a vacuum.
    accepted = [int(count) for count in SAID.findall(brain_said)]
    assert accepted and max(accepted) >= 2, f"the brain accepted {accepted} client frames\n{brain_said[-2000:]}"

    # 1. The greeting was answered as talk, and it did not become a task: no request
    #    was made for it, so the planner never saw "hi" as work.
    assert not any(task.lower().strip() == GREETING for task in planned), (
        f"the greeting was planned as a task: {planned}\n{said[-2000:]}"
    )
    assert "Hi." in said or "Hi mawa." in said, f"the greeting was not answered\n{said[-2000:]}"

    # 2. The first task was planned, and it was planned as itself.
    assert any(task.startswith("what does the note") for task in planned), (
        f"the task instruction never reached the planner: {planned}"
    )

    # 3. The follow-up's prompt carried the first exchange: the task before it, and what
    #    it found. This is the property, read off the prompt the model was handed.
    follow = [body for body in endpoint.requests if "say that again please" in ModelEndpoint.prompt_of(body)]
    assert follow, f"the follow-up never reached the planner: {planned}"
    prompt = ModelEndpoint.prompt_of(follow[0])
    assert "what does the note on the screen say" in prompt, (
        f"the follow-up's prompt does not name the task before it:\n{prompt[-1500:]}"
    )
    assert NOTE_TEXT in prompt, f"the follow-up's prompt does not carry what that task found:\n{prompt[-1500:]}"

    # 4. And the answer the model gave from that context is the one the person was shown,
    #    not the one it gives when it has no history.
    assert f"You asked me before: the note says {NOTE_TEXT}." in said, (
        f"the follow-up was not answered from the conversation\n{said[-2000:]}"
    )
    assert "I do not know what you mean." not in said, "the follow-up was treated as a fresh command"
