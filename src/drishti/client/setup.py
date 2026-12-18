"""The first run: from an installed app to one finished task.

A person who installs Drishti has three questions and no page that answers them:
which keys to hold, whether it has a model to think with, and how to get it onto
their phone. This is the page that answers all three, once, on the machine it
runs on, and then never opens again.

Three rules it keeps, because each one is a way a first run usually lies:

* **It shows readings, not intentions.** A model is ready because a key is in the
  environment or a local server answered with its model list, not because a
  folder exists. The first task is done when the session says a task is done.
* **It does not spend and it does not store a key.** Both ways it offers are
  free. A key is only ever named by the environment variable that holds it; the
  one thing this module writes is `local_llm`, which is a model name, not a
  secret.
* **It is not reachable from anywhere else.** The server binds loopback, the
  path carries a token made for this run, and a request whose Host is not this
  PC is refused. A page on another site cannot drive it.

The server is started by `drishti.client.__main__` on the first launch and
stopped when the client exits, so the page and the session it reports on share
one lifetime.
"""

from __future__ import annotations

import time

import hmac
import json
import os
import queue
import secrets
import threading
import tomllib
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from .. import config as config_module
from .. import readiness
from . import firstrun
from .practice_page import PAGE as PRACTICE_PAGE
from .setup_page import PAGE

HOTKEY_KEYS = ("Ctrl", "Alt", "Space")

# The vendors a person can have a key for, in the order the page offers them. The
# middle name is the environment variable, which is the only place this product
# keeps a key: nothing here reads, prints or writes its value.
KEY_VENDORS: tuple[tuple[str, str, str], ...] = (
    ("openrouter", "OPENROUTER_API_KEY", "OpenRouter"),
    ("groq", "GROQ_API_KEY", "Groq"),
    ("openai", "OPENAI_API_KEY", "OpenAI"),
    ("anthropic", "ANTHROPIC_API_KEY", "Anthropic"),
    ("gemini", "GEMINI_API_KEY", "Gemini"),
)

# The local model the page offers to pull: the same one `free_models` names as the
# fallback, so a machine set up from this page and a machine set up from the
# config block end up with the same spec.
LOCAL_MODEL = "ollama:qwen3-vl:8b"
LOCAL_PULL = "ollama pull qwen3-vl:8b"

Probe = Callable[[str, Any], Any]
StartBridge = Callable[..., Any]
OpenBrowser = Callable[[str], bool]

MAX_BODY = 8 << 10


# --------------------------------------------------------------- what is here


@dataclass(frozen=True)
class Model:
    """The answer to "can this thing think", with the sentence that says why."""

    kind: str  # "key" | "local" | "none"
    label: str
    detail: str
    source: str = ""
    # A local spec the page can save for the person, when one is running and this
    # build is not set to use it yet.
    offer: str = ""

    @property
    def ready(self) -> bool:
        return self.kind in ("key", "local")

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "ready": self.ready,
            "label": self.label,
            "detail": self.detail,
            "source": self.source,
            "offer": self.offer,
        }


def _probe_local(spec: str, cfg: Any) -> Any:
    from ..engine import local_llm

    return local_llm.probe(spec, cfg)


def local_server(
    cfg: config_module.Config, probe: Probe | None = None
) -> tuple[tuple[str, tuple[str, ...]] | None, str]:
    """((vendor, models) or None, and why the check failed when it did).

    A read, the same one `drishti doctor` makes: nothing is started and nothing is
    pulled. A server that answers with no models is not a model, so it is skipped.

    A check that could not run is not the same as a check that found nothing, and
    the second half of the answer says which: a first run that quietly reported
    "no model" because an import was missing would send a person to install Ollama
    for a bug in this file.
    """
    ask = probe or _probe_local
    failures: list[str] = []
    for vendor in ("ollama", "llamacpp"):
        try:
            found = ask(f"{vendor}:local", cfg)
        except Exception as exc:  # a misconfigured base url is a no, not a crash on a first run
            failures.append(f"{vendor}: {type(exc).__name__}: {exc}")
            continue
        models = tuple(str(model) for model in (getattr(found, "models", ()) or ()))
        if models:
            return (vendor, models), ""
    return None, "; ".join(failures)


def detect(cfg: config_module.Config | None = None, *, probe: Probe | None = None) -> Model:
    """What this machine can think with, in the order the brain will try it.

    A configured local model comes first because that is what the brain uses
    first; then a key in the environment; then a local server that is running but
    is not configured, which the page can save in one press.
    """
    cfg = cfg or config_module.load_config()
    configured = str(getattr(cfg, "local_llm", "") or "").strip()
    if configured:
        vendor, _, model = configured.partition(":")
        try:
            found = (probe or _probe_local)(configured, cfg)
        except Exception:
            found = None
        models = tuple(str(name) for name in (getattr(found, "models", ()) or ()))
        if model and (model in models or f"{model}:latest" in models):
            return Model(
                "local",
                f"your local model: {model}",
                f"{vendor} on this machine answered with it, and your config names it",
                configured,
            )
    for vendor, env, label in KEY_VENDORS:
        if cfg.api_key(vendor):
            source = cfg.api_key_source(vendor) or env
            return Model("key", f"{label} free tier", f"a key is set in {source}", source)
    running, failure = local_server(cfg, probe)
    if running is not None:
        vendor, models = running
        return Model(
            "none",
            f"{vendor} is running: {models[0]}",
            "it is on this machine, but Drishti is not set to use it yet. Use this model, then reopen Drishti.",
            "",
            f"{vendor}:{models[0]}",
        )
    detail = "no key in the environment, and no local server answered"
    if failure:
        detail += f" (the local check could not run: {failure})"
    return Model("none", "no model yet", detail)


# ------------------------------------------------------- saving a local choice


def save_local_model(spec: str, path: Path | None = None) -> Path:
    """Put `local_llm = "<spec>"` in the person's config file, and nothing else.

    The line goes above the first table header, because a bare key after a `[...]`
    header belongs to that table and would silently set the wrong thing. An
    existing top-level `local_llm` is replaced instead of duplicated, and the file
    is read back after the write: a config that does not parse, or that does not
    carry the value, is an error rather than a saved line nobody will notice.
    """
    target = Path(path) if path is not None else config_module.config_dir() / "config.toml"
    try:
        current = target.read_text(encoding="utf-8")
    except FileNotFoundError:
        current = ""
    except OSError as exc:
        raise ValueError(f"{target} cannot be read ({exc})") from exc
    if current.strip():
        try:
            tomllib.loads(current)
        except tomllib.TOMLDecodeError as exc:
            raise ValueError(f"{target} is not valid TOML, so it was left alone ({exc})") from exc

    line = f'local_llm = "{spec}"'
    lines = current.splitlines()
    replaced = False
    for index, existing in enumerate(lines):
        stripped = existing.strip()
        if stripped.startswith("[") or stripped.startswith("#"):
            continue
        if stripped.split("=", 1)[0].strip() == "local_llm":
            lines[index] = line
            replaced = True
            break
    if not replaced:
        lines.insert(0, line)
    body = "\n".join(lines).rstrip("\n") + "\n"

    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".new")
    temporary.write_text(body, encoding="utf-8")
    os.replace(temporary, target)
    saved = tomllib.loads(target.read_text(encoding="utf-8"))
    if saved.get("local_llm") != spec:
        raise ValueError(f"{target} did not keep the model line")
    return target


# ----------------------------------------------------------------- the phone


class Phones:
    """The pairing the page offers, started by a press and never at launch.

    The bridge is the phone feature the product already has: a page on the local
    network, six digits on the phone, and a consent page on this PC that is the
    only thing able to answer them. Nothing new is invented here; this only holds
    the server it returns so the page can say whether it is up and who is in.
    """

    def __init__(self, brain_port: int, start_bridge: StartBridge | None = None) -> None:
        self.brain_port = brain_port
        self._start = start_bridge
        self._server: Any = None
        self._pairing: Any = None
        self.error = ""
        self._lock = threading.Lock()

    def begin(self) -> None:
        with self._lock:
            if self._server is not None:
                return
            try:
                if self._start is None:
                    from ..phone import bridge

                    server, pairing = bridge.start(brain_port=self.brain_port, host="0.0.0.0", port=8787)
                    lan = bridge.lan_address()
                else:
                    server, pairing = self._start(brain_port=self.brain_port)
                    lan = "127.0.0.1"
            except Exception as exc:  # a busy port is a sentence, not a first run that dies
                self.error = f"the phone server did not start ({type(exc).__name__}: {exc})"
                return
            self._server = server
            self._pairing = pairing
            self._lan = lan

    @property
    def started(self) -> bool:
        return self._server is not None

    def state(self) -> dict[str, Any]:
        paired = bool(getattr(self._pairing, "paired", False))
        return {
            "started": self.started,
            "url": f"http://{getattr(self, '_lan', '127.0.0.1')}:8787" if self.started else "",
            "consent": "http://127.0.0.1:8787/consent" if self.started else "",
            "paired": paired,
            "label": str(getattr(self._pairing, "admitted", "") or ""),
            "error": self.error,
        }

    def stop(self) -> None:
        server = self._server
        self._server = None
        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception:  # stopping is best effort; the process is going anyway
                pass


# ----------------------------------------------------------------- the page


# ----------------------------------------------------------------- the steps

# The two things a first run has to get to. Not a checklist a person ticks: each one
# is answered by a reading of this machine or of the run itself, and the page has no
# way to mark either one done by a press.
MODEL_STEP = "model"
TASK_STEP = "first-task"


@dataclass(frozen=True)
class Step:
    """One thing the first run has to get to, and the reading that says it did."""

    key: str
    title: str
    done: bool
    evidence: str

    def as_dict(self) -> dict[str, Any]:
        return {"key": self.key, "title": self.title, "done": self.done, "evidence": self.evidence}


def worked(task: dict[str, Any], mode: str) -> tuple[bool, str]:
    """Whether the session's own record holds a request that worked, and what it says.

    `done` is a request the run finished. `planned` is what a dry run ends as: it read
    the screen and formed a plan and was never allowed to act, so it proves the pipeline
    and not the click, and the page says which of the two it got. A dry run that could
    never finish this step would leave the page coming back for a reason the person
    cannot fix from the page, so in dry-run mode a finished plan counts - with the word
    "planned" in the evidence rather than the word "did".
    """
    states = ("done", "planned") if mode == "dry-run" else ("done",)
    for entry in reversed(list(task.get("tasks") or [])):
        state = str(entry.get("state") or "")
        if state not in states:
            continue
        title = str(entry.get("title") or "").strip()
        verb = "planned" if state == "planned" else "did"
        return True, f'{verb} "{title}"' if title else verb
    return False, ""


def steps(model: Model, task: dict[str, Any], mode: str) -> list[Step]:
    """The first run's steps, each answered by a reading rather than a press.

    The second one is the signal that matters, and opensky uses the same one: its main
    process calls `setup.ended(kind)` from `end()`, the one place a request says how it
    went ("the practice in setup moves on when a request has worked"), so its setup
    advances on a request that worked and never on a button. Ours advanced on the
    checklist: a person could click through without knowing whether anything worked, and
    a person whose first request had worked was still told to keep setting up.
    """
    found, evidence = worked(task, mode)
    return [
        Step(
            MODEL_STEP,
            "A model to think with",
            model.ready,
            model.label if model.ready else model.detail,
        ),
        Step(
            TASK_STEP,
            "One request that worked",
            found,
            evidence or "no request has finished yet: hold the keys and say something",
        ),
    ]


def task_state(report: Any) -> dict[str, Any]:
    """What the session has actually done, for the page's last card."""
    tasks = []
    for task in getattr(report, "tasks", []) or []:
        if not isinstance(task, dict):
            continue
        tasks.append({"title": str(task.get("title", "")), "state": str(task.get("state", ""))})
    said = [str(line) for line in (getattr(report, "said", []) or [])]
    errors = [str(error.get("message") or error) for error in (getattr(report, "errors", []) or [])]
    return {"tasks": tasks[-8:], "said": said[-4:], "errors": errors[-2:]}


def marker() -> Path:
    return firstrun.state_dir() / "setup-seen"


def seen() -> bool:
    return marker().exists()


def mark_seen() -> None:
    try:
        path = marker()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("seen\n", encoding="utf-8")
    except OSError:
        pass


class _ThreadedServer(ThreadingHTTPServer):
    """A server that answers from a fixed pool, so a stop can wait for the work.

    Two shapes were wrong before this one. With the standard library's handler threads
    (`daemon_threads = True`) nothing tracked or joined the thread answering a request,
    so a server could be closed and dropped while a handler was still reading from its
    socket: on the Windows runner that surfaced as the interpreter aborting inside a
    garbage collection on the server's own thread, `Windows fatal exception: code
    0x80000003`, with a test's request still waiting for its answer. Tracking those
    threads and joining them fixed that, but it left a thread being created for every
    request - `ThreadingMixIn.process_request` builds a `threading.Thread`, and
    `Thread.__init__` registers itself in `threading._dangling` - and the next abort on
    the Windows runner came from exactly there: a collection faulting under
    `_weakrefset.add` in `Thread.__init__`, on the request path.

    So the threads are made once, when the server starts, and a request is handed to
    whichever one is free. A request that arrives while they are all busy waits in the
    queue rather than being refused: it has already been accepted, and refusing it would
    be a page that breaks under its own second click. `drain` waits for the queued and
    running requests and then lets the pool go, so no thread outlives a stop and nothing
    is dropped under a live request.
    """

    # Four. The page fetches its assets and polls `api/state` while a POST may be
    # running `detect()` or a save, which take seconds, and a browser opens several
    # connections to one host at once. One thread would put the poll behind a check, so
    # the page would look dead exactly while it is working. Four covers the page's own
    # parallel fetches and a check together, and because a request waits rather than
    # being refused this is not a capacity limit - it is how many can be answered at the
    # same moment.
    POOL_SIZE = 4

    block_on_close = False  # the join happens in `drain`, with a deadline

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._work: queue.Queue[tuple[Any, Any] | None] = queue.Queue()
        self._handlers: list[threading.Thread] = []
        self._busy = 0
        self._lock = threading.Lock()
        for index in range(self.POOL_SIZE):
            thread = threading.Thread(
                target=self._answer_requests,
                name=f"drishti-setup-handler-{index}",
                daemon=True,
            )
            self._handlers.append(thread)
            thread.start()

    def process_request(self, request: Any, client_address: Any) -> None:
        """Hand the request to a free handler. A full pool makes it wait, never refuse."""
        self._work.put((request, client_address))

    def _answer_requests(self) -> None:
        while True:
            item = self._work.get()
            if item is None:
                return
            request, client_address = item
            with self._lock:
                self._busy += 1
            try:
                self.process_request_thread(request, client_address)
            finally:
                with self._lock:
                    self._busy -= 1

    def drain(self, timeout_s: float) -> None:
        """Wait for the queued and running requests, then let the handler threads go.

        Called after `shutdown()` has stopped the accept loop and `server_close()` has
        closed the listening socket, so nothing can be queued behind this. A request
        that never finishes is reported rather than waited on for ever.
        """
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            with self._lock:
                busy = self._busy
            if busy == 0 and self._work.empty():
                break
            time.sleep(0.01)
        with self._lock:
            busy = self._busy
        left = busy + self._work.qsize()
        if left:
            print(f"[setup] {left} request(s) still running after {timeout_s:.1f}s", flush=True)
        for _ in self._handlers:
            self._work.put(None)
        for thread in self._handlers:
            thread.join(max(0.0, deadline - time.monotonic()))


def _controls(body: dict[str, Any]) -> list[dict[str, Any]]:
    """The page's control table, as much of it as is shaped like one.

    A malformed table is dropped rather than repaired: a control with no box is not a
    control, and inventing one would give the resolver a name to press that the page
    never drew.
    """
    raw = body.get("controls")
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def _rect(body: dict[str, Any]) -> dict[str, Any] | None:
    raw = body.get("canvas")
    return raw if isinstance(raw, dict) else None


class SetupServer:
    """The page, its JSON, and the loopback door it is served behind."""

    def __init__(
        self,
        *,
        cfg: config_module.Config | None = None,
        probe: Probe | None = None,
        phones: Phones | None = None,
        say: Callable[[str], tuple[bool, str]] | None = None,
        task: Callable[[], dict[str, Any]] | None = None,
        token: str | None = None,
        port: int = 0,
        host: str = "127.0.0.1",
        mode: str = "background",
        practice: Any = None,
        pieces: Callable[[], list[Any]] | None = None,
    ) -> None:
        self.cfg = cfg
        # The practice canvas, when this launch offers one. It is a reading like the
        # model line: the page shows what the canvas recorded, and the canvas is what
        # decides a lesson is learned. None means this server has no practice page, and
        # the route says so rather than serving a page with nothing behind it.
        self.practice = practice
        # What this launch runs as. The page says it out loud, because "drive" is
        # the difference between a first run that can act on the screen in front of
        # the person and one that waits for an app name they cannot give it.
        self.mode = mode
        self.probe = probe
        self.phones = phones
        self._say = say
        self._task = task or (lambda: {"tasks": [], "said": [], "errors": []})
        # The readiness report, injected so a test does not read the machine it runs on.
        self._pieces = pieces
        self._found: list[Any] | None = None
        self.token = token or secrets.token_urlsafe(16)
        self.host = host
        self.port = port
        self._httpd: _ThreadedServer | None = None
        self._thread: threading.Thread | None = None
        self._model: Model | None = None
        self.done = False
        # The page was closed. Not the same as the first run being finished: a page that
        # was closed without a request that worked comes back next launch.
        self.closed = False

    # -- the reading the page shows
    def model(self, *, again: bool = False) -> Model:
        if self._model is None or again:
            try:
                self._model = detect(self.cfg, probe=self.probe)
            except Exception as exc:  # a broken config is a sentence on the page
                self._model = Model("none", "the model check failed", f"{type(exc).__name__}: {exc}")
        return self._model

    def machine(self, *, again: bool = False) -> dict[str, Any]:
        """What this machine can do, from the readiness report.

        The page shows this next to the steps rather than as one of them: a missing
        microphone library is why a request would fail, not a hoop to click through, and
        a person who does not want voice should still be able to finish the first run.
        """
        if self._found is None or again:
            try:
                self._found = list(self._pieces() if self._pieces is not None else readiness.pieces())
            except Exception as exc:  # a check that cannot run is not a machine that is ready
                return {"ready": False, "missing": [f"the readiness check could not run ({exc})"], "count": 0}
        missing = [piece.line() for piece in self._found if not piece.ok]
        return {"ready": not missing, "missing": missing[:4], "count": len(self._found)}

    def state(self) -> dict[str, Any]:
        task = self._task()
        found = steps(self.model(), task, self.mode)
        return {
            "hotkey": list(HOTKEY_KEYS),
            "mode": self.mode,
            "model": self.model().as_dict(),
            "phone": self.phones.state() if self.phones is not None else {"started": False},
            "task": task,
            "steps": [step.as_dict() for step in found],
            "complete": all(step.done for step in found),
            "machine": self.machine(),
            "done": self.done,
            "closed": self.closed,
            "pull": LOCAL_PULL,
            "practice": self.practice_summary(),
        }

    def practice_summary(self) -> dict[str, Any]:
        """Whether the practice is on offer, and what it measured when it finished.

        The first-run page shows this as one line. It is read from the record, so a
        number that came from a practice that was abandoned is not shown as a time.
        """
        if self.practice is None:
            return {"available": False}
        record = self.practice.record()
        return {
            "available": True,
            "done": bool(record.get("done")),
            "seconds_install_to_first_task": record.get("seconds_install_to_first_task"),
            "seconds_in_practice": record.get("seconds_in_practice"),
            "install_source": record.get("install_source"),
        }

    # -- lifetime
    def start(self) -> str:
        handler = self._handler()
        self._httpd = _ThreadedServer((self.host, self.port), handler)
        self.port = int(self._httpd.server_address[1])
        self._thread = threading.Thread(target=self._httpd.serve_forever, name="drishti-setup", daemon=True)
        self._thread.start()
        return self.url()

    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/s/{self.token}/"

    def stop(self, *, drain_s: float = 3.0) -> None:
        """Stop accepting, let the requests in flight finish, then let the threads go.

        The order is the whole point. This used to shut the server down and close it
        while a request was still being answered, with the handler threads marked daemons
        so nothing joined them: the objects those threads were reading through could be
        collected underneath them, and on the Windows runner that surfaced as the
        interpreter aborting inside a garbage collection on the server's own thread -
        `Windows fatal exception: code 0x80000003`, with the test's request still waiting
        for its answer. Nothing to read, no failing test, the whole job red.

        So: `shutdown()` stops the accept loop and waits for it to leave its select,
        `server_close()` closes the socket, and the handler threads are joined with a
        deadline - a client that never finishes is reported rather than waited on for
        ever. The requests already accepted get their answer first. The threads being
        joined are the fixed pool `_ThreadedServer` makes when it starts, not one made
        per request.
        """
        httpd = self._httpd
        self._httpd = None
        if httpd is not None:
            try:
                httpd.shutdown()
                httpd.server_close()
                httpd.drain(drain_s)
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(drain_s)
            self._thread = None
        if self.phones is not None:
            self.phones.stop()

    # -- the door
    def _base(self) -> str:
        return f"/s/{self.token}"

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        setup = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "drishti-setup/1"
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt: str, *args: Any) -> None:
                return

            # ------------------------------------------------------- plumbing
            def _send(self, code: int, body: bytes, ctype: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
                self.end_headers()
                self.wfile.write(body)

            def _json(self, code: int, payload: dict[str, Any]) -> None:
                self._send(code, json.dumps(payload).encode(), "application/json")

            def _text(self, code: int, words: str) -> None:
                self._send(code, words.encode(), "text/plain; charset=utf-8")

            def _port(self) -> int:
                address = self.server.server_address
                if not isinstance(address, tuple):
                    raise RuntimeError(f"the server's address is not a socket address: {address!r}")
                return int(address[1])

            def _is_this_pc(self) -> bool:
                host = (self.headers.get("Host") or "").strip()
                port = self._port()
                return host in (f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}")

            def _token_ok(self, path: str) -> bool:
                wanted = setup.token
                if not path.startswith("/s/"):
                    return False
                found = path[len("/s/") :].split("/", 1)[0]
                return hmac.compare_digest(found, wanted)

            def _rest(self, path: str) -> str:
                rest = path[len("/s/") :]
                return rest.split("/", 1)[1] if "/" in rest else ""

            def _body(self) -> dict[str, Any]:
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    return {}
                if length <= 0 or length > MAX_BODY:
                    return {}
                ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                if ctype != "application/json":
                    return {}
                try:
                    parsed = json.loads(self.rfile.read(length))
                except ValueError:
                    return {}
                return parsed if isinstance(parsed, dict) else {}

            def _gate(self) -> bool:
                """Every request: this PC, and this run's token. Nothing else gets in."""
                if not self._is_this_pc():
                    self._text(HTTPStatus.FORBIDDEN, "this page is served to the PC it runs on, not to another machine")
                    return False
                if not self._token_ok(urlsplit(self.path).path):
                    self._text(HTTPStatus.NOT_FOUND, "no such page")
                    return False
                return True

            # --------------------------------------------------------- routes
            def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
                if not self._gate():
                    return
                rest = self._rest(urlsplit(self.path).path)
                if rest in ("", "/"):
                    self._send(HTTPStatus.OK, PAGE.encode(), "text/html; charset=utf-8")
                    return
                if rest == "api/state":
                    self._json(HTTPStatus.OK, setup.state())
                    return
                if rest == "practice" and setup.practice is not None:
                    self._send(HTTPStatus.OK, PRACTICE_PAGE.encode(), "text/html; charset=utf-8")
                    return
                if rest == "api/practice" and setup.practice is not None:
                    self._json(HTTPStatus.OK, setup.practice.state())
                    return
                self._json(HTTPStatus.NOT_FOUND, {"error": "no such page"})

            def _practice(self, action: str, body: dict[str, Any]) -> None:
                """The canvas's own four reports, and nothing else.

                Every one of them is the page telling the server what it measured or what
                it did, and the server judging it. Nothing here can make the page act
                outside itself: the only instruction that travels back is a line naming one
                of the three controls this canvas draws.
                """
                canvas = setup.practice
                if action == "canvas":
                    self._json(HTTPStatus.OK, {"state": canvas.draw(_controls(body), _rect(body))})
                    return
                if action == "hold":
                    keys = body.get("keys")
                    held = body.get("held_ms")
                    if not isinstance(keys, list) or not isinstance(held, (int, float)):
                        self._json(HTTPStatus.BAD_REQUEST, {"error": "a hold needs the keys and how long"})
                        return
                    self._json(HTTPStatus.OK, {"state": canvas.hold([str(key) for key in keys], float(held))})
                    return
                if action == "say":
                    canvas.draw(_controls(body), _rect(body))
                    text = str(body.get("text", ""))[:400]
                    self._json(HTTPStatus.OK, canvas.say(text))
                    return
                if action == "carried":
                    report = {"hit": str(body.get("hit", "")), "controls": _controls(body)}
                    self._json(HTTPStatus.OK, canvas.carried(report))
                    return
                if action == "reset":
                    self._json(HTTPStatus.OK, {"state": canvas.reset()})
                    return
                self._json(HTTPStatus.NOT_FOUND, {"error": "no such page"})

            def do_POST(self) -> None:  # noqa: N802
                if not self._gate():
                    return
                rest = self._rest(urlsplit(self.path).path)
                body = self._body()
                if rest == "api/check":
                    setup.model(again=True)
                    setup.machine(again=True)
                    self._json(HTTPStatus.OK, {"state": setup.state()})
                    return
                if rest == "api/use-local":
                    spec = str(body.get("spec", "")).strip()
                    try:
                        saved = save_local_model(spec) if spec else None
                    except ValueError as exc:
                        self._json(HTTPStatus.OK, {"saved": False, "error": str(exc), "state": setup.state()})
                        return
                    self._json(
                        HTTPStatus.OK,
                        {"saved": saved is not None, "path": str(saved or ""), "state": setup.state()},
                    )
                    return
                if rest == "api/phone":
                    if setup.phones is not None:
                        setup.phones.begin()
                    self._json(HTTPStatus.OK, {"state": setup.state()})
                    return
                if rest == "api/say":
                    text = str(body.get("text", "")).strip()
                    if not text:
                        self._json(HTTPStatus.BAD_REQUEST, {"accepted": False, "error": "say what it should do first"})
                        return
                    if setup._say is None:
                        self._json(HTTPStatus.OK, {"accepted": False, "error": "the session is not open yet"})
                        return
                    accepted, why = setup._say(text[:1000])
                    self._json(HTTPStatus.OK, {"accepted": accepted, "error": why, "state": setup.state()})
                    return
                if rest.startswith("api/practice/") and setup.practice is not None:
                    self._practice(rest[len("api/practice/") :], body)
                    return
                if rest == "api/done":
                    # The page closes either way. What the press cannot do is mark the
                    # first run finished: that comes from the run's own record of a
                    # request that worked, so the marker is written only when the steps
                    # are all done. A first run that is not finished comes back next
                    # launch, at the step it is on, which is what a setup page is for.
                    now = setup.state()
                    complete = bool(now["complete"])
                    if complete:
                        mark_seen()
                    setup.closed = True
                    setup.done = complete
                    blocked = "" if complete else next(
                        (str(step["title"]) for step in now["steps"] if not step["done"]), ""
                    )
                    self._json(
                        HTTPStatus.OK,
                        {"done": complete, "closed": True, "blocked_by": blocked, "state": now},
                    )
                    return
                self._json(HTTPStatus.NOT_FOUND, {"error": "no such page"})

        return Handler


def open_page(url: str) -> bool:
    """Open the page in whatever browser this machine has. A no-op that says so if none."""
    try:
        import webbrowser

        return bool(webbrowser.open(url))
    except Exception:
        return False
