"""The practice page over the real server: the door, the routes, and a finished run.

What is held down here is what the page can and cannot do, because a practice that can do
more than practice would be the first run taking a liberty:

* the page is behind the same door as the first-run page - this PC's Host, this run's
  token - and a server built without a practice canvas serves no practice route at all;
* the whole practice can be finished over the API with no model key in the environment,
  no brain, no session, and no connection to anything but loopback. The test makes every
  outbound connect fail, so a run that reached for a provider would fail here rather than
  pass as an offline one;
* the number that comes out is on disk as `practice.json`, and it is the number the
  command line prints, so a runner and a person read the same measurement.

The browser half - real keys, real clicks, a person's own sentences - is
`tests/test_practice_browser.py`, which skips on a machine with no Chromium.
"""

from __future__ import annotations

import io
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from drishti.client import practice, setup


@pytest.fixture(autouse=True)
def state_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "state"
    monkeypatch.setenv("DRISHTI_STATE_DIR", str(folder))
    for vendor in ("OPENROUTER_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(vendor, raising=False)
    return folder


@pytest.fixture()
def server() -> Any:
    canvas = practice.Practice()
    page = setup.SetupServer(practice=canvas, token="a-token-for-this-run", mode="practice")
    url = page.start()
    yield page, url
    page.stop()


def get(url: str, *, headers: dict[str, str] | None = None) -> tuple[int, str]:
    request = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:
            return answer.status, answer.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def post(url: str, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
    data = json.dumps(body or {}).encode()
    request = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:
            return answer.status, json.loads(answer.read() or b"{}")
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw or b"{}")
        except ValueError:
            # The door answers a wrong token in words, not in JSON.
            return exc.code, {"error": raw.decode("utf-8", "replace")}


def canvas(*, checked: bool = False, value: str = "", finished: bool = False) -> list[dict[str, Any]]:
    return [
        {"id": "practice-note", "role": "edit", "title": "Practice note", "x": 40, "y": 120, "w": 200, "h": 32,
         "value": value, "checked": False, "finished": False},
        {"id": "practice-done", "role": "checkbox", "title": "Practice done", "x": 40, "y": 170, "w": 20, "h": 20,
         "value": "", "checked": checked, "finished": False},
        {"id": "practice-finish", "role": "button", "title": "Finish practice", "x": 40, "y": 210, "w": 120, "h": 32,
         "value": "", "checked": False, "finished": finished},
    ]


# ------------------------------------------------------------------------ the door


def test_the_practice_page_is_served_under_this_run_s_token(server: Any) -> None:
    page, url = server
    status, body = get(url + "practice")
    assert status == 200
    assert "practice canvas" in body
    assert "Ctrl" in body and "Alt" in body and "Space" in body
    assert "No model key, no network" in body


def test_a_wrong_token_gets_nothing(server: Any) -> None:
    page, url = server
    wrong = url.replace("a-token-for-this-run", "not-the-token")
    assert get(wrong + "practice")[0] == 404
    assert post(wrong + "api/practice/hold", {"keys": ["Control", "Alt", "Space"], "held_ms": 400})[0] == 404


def test_a_refused_request_has_its_body_read_before_the_close() -> None:
    """A gate refusal closes the connection, so the body must be gone before the close.

    Measured on main at `062e3c6b`, windows-shard 3: a POST with a wrong token answered
    404 and the client saw `ConnectionAbortedError: [WinError 10053]`. The gate runs before
    `_body`, so the bytes stayed in the socket, and closing a socket with unread input
    makes Windows reset the connection - which discards the reply the client was waiting
    for. The assertion is on the stream's own position: the bytes are gone.
    """
    body = b'{"keys": ["Control", "Alt", "Space"], "held_ms": 400}'
    stream = io.BytesIO(body)
    setup._drain_body(stream, {"Content-Length": str(len(body))})
    assert stream.tell() == len(body), "the body was left in the socket for the close to reset"

    nothing = io.BytesIO(b"")
    setup._drain_body(nothing, {})
    assert nothing.tell() == 0, "a request with no body has nothing to drain"


def test_a_host_that_is_not_this_pc_gets_nothing(server: Any) -> None:
    page, url = server
    port = url.split(":")[2].split("/")[0]
    status, body = get(url + "practice", headers={"Host": f"example.com:{port}"})
    assert status == 403
    assert "not to another machine" in body


def test_a_server_with_no_canvas_serves_no_practice_route() -> None:
    page = setup.SetupServer(token="t", mode="practice")
    url = page.start()
    try:
        assert get(url + "practice")[0] == 404
        assert get(url + "api/practice")[0] == 404
        assert post(url + "api/practice/say", {"text": "tick practice done"})[0] == 404
    finally:
        page.stop()


def test_the_first_run_page_shows_the_practice_as_an_offer(server: Any) -> None:
    page, url = server
    status, body = get(url + "api/state")
    assert status == 200
    state = json.loads(body)
    assert state["practice"] == {
        "available": True,
        "done": False,
        "seconds_install_to_first_task": None,
        "seconds_in_practice": state["practice"]["seconds_in_practice"],
        "install_source": "first-launch",
    }


def test_the_first_answer_does_not_wait_for_the_machine_to_be_read(state_dir: Path) -> None:
    """The offer is in the first answer, and the readings are not waited for.

    The model, machine, local-server and voice rows are measurements, and on a real
    machine two of them start a child process: `python -m drishti speech-model status`
    and, on Windows, powershell asking WMI for the graphics card. Taken inside the
    request, that is the page a person with no key and no model has going quiet for
    seconds - on 36e105dd's Windows run, longer than the five seconds this file waits.

    Held behind a gate here, the probe is that slow measurement. The answer must still
    arrive at once, carrying the one row that is a record read rather than a
    measurement, and the measured rows must arrive on a later poll.
    """
    gate = threading.Event()

    def held(*_args: Any, **_kwargs: Any) -> Any:
        gate.wait(30)
        return None

    page = setup.SetupServer(practice=practice.Practice(), token="t", mode="practice", probe=held)
    url = page.start()
    try:
        started = time.monotonic()
        status, body = get(url + "api/state")
        took = time.monotonic() - started
        assert status == 200
        assert took < 1.0, f"the first answer waited {took:.1f}s for a reading it did not need"
        first = json.loads(body)
        assert first["practice"]["available"] is True
        assert first["practice"]["done"] is False
        assert first["model"]["kind"] == "measuring"
        assert first["machine"]["measuring"] is True
        assert first["local"]["measuring"] is True
        assert first["speech"]["measuring"] is True

        gate.set()
        deadline = time.monotonic() + 10
        shown = first
        while time.monotonic() < deadline:
            shown = json.loads(get(url + "api/state")[1])
            if shown["model"]["kind"] != "measuring":
                break
            time.sleep(0.05)
        assert shown["model"]["kind"] != "measuring", "the reading never reached the page"
    finally:
        gate.set()
        page.stop()


# ------------------------------------------------------------------- a whole practice


def test_the_whole_practice_can_be_finished_with_no_key_and_no_network(
    server: Any, state_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The claim this mode is built on, checked the only way it can be: by trying.

    Every connect to anything but loopback raises, so a practice that reached for a
    provider - a model, a probe, a telemetry call - fails here. Nothing about the flow is
    mocked: the page's reports go over the real HTTP server and the real state machine
    judges them.
    """
    page, url = server
    real_connect = socket.socket.connect

    def only_loopback(self: socket.socket, address: Any) -> Any:
        host = address[0] if isinstance(address, tuple) else ""
        if str(host) not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"the practice tried to connect to {address!r}")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", only_loopback)

    assert post(url + "api/practice/canvas", {"controls": canvas(), "canvas": {"x": 0, "y": 0, "w": 400, "h": 400}})[0] == 200
    status, state = post(url + "api/practice/hold", {"keys": ["Control", "Alt", "Space"], "held_ms": 420})
    assert status == 200 and state["state"]["chord"] is not None

    # What the page sends with the sentence is the canvas as it is now, and what it sends
    # after carrying the line out is the canvas re-read. The difference between the two is
    # the whole check: a task is done because the canvas changed, not because a click was
    # sent.
    steps = (
        ("tick practice done", canvas(), "practice-done", canvas(checked=True)),
        ("type hello into the practice note", canvas(checked=True), "practice-note",
         canvas(checked=True, value="hello")),
        ("press finish practice", canvas(checked=True, value="hello"), "practice-finish",
         canvas(checked=True, value="hello", finished=True)),
    )
    for sentence, before, hit, after in steps:
        status, answer = post(url + "api/practice/say", {"text": sentence, "controls": before})
        assert status == 200 and answer["ok"] is True, answer
        status, carried = post(url + "api/practice/carried", {"hit": hit, "controls": after})
        assert status == 200 and carried["ok"] is True, carried

    record = json.loads((state_dir / "practice.json").read_text(encoding="utf-8"))
    assert record["done"] is True
    assert record["needed"] == {"model": "none", "network": "none", "permissions": "none"}
    assert record["seconds_install_to_first_task"] is not None
    assert [task["line"] for task in record["tasks"]] == ["press #2", "type #1 \"hello\"", "press #3"]

    status, body = get(url + "api/state")
    shown = json.loads(body)["practice"]
    assert shown["done"] is True
    assert shown["seconds_install_to_first_task"] == record["seconds_install_to_first_task"]


def test_a_sentence_it_cannot_read_is_refused_over_the_wire(server: Any) -> None:
    page, url = server
    post(url + "api/practice/canvas", {"controls": canvas()})
    post(url + "api/practice/hold", {"keys": ["Control", "Alt", "Space"], "held_ms": 400})
    status, answer = post(url + "api/practice/say", {"text": "open notepad and type the shopping list"})
    assert status == 200
    assert answer["ok"] is False
    assert answer["known"] == list(practice.SENTENCES)
    assert "knows three sentences" in answer["error"]


def test_a_hold_that_is_not_a_hold_is_refused(server: Any) -> None:
    page, url = server
    status, answer = post(url + "api/practice/hold", {"keys": "Control+Alt+Space", "held_ms": 400})
    assert status == 400
    assert "needs the keys" in answer["error"]


def test_a_canvas_of_nonsense_is_dropped_rather_than_repaired(server: Any) -> None:
    page, url = server
    status, answer = post(
        url + "api/practice/canvas",
        {
            "controls": [
                "not a control",
                {"id": "somebody-elses-button", "role": "button", "title": "Pay now", "x": 0, "y": 0, "w": 10, "h": 10},
                {"id": "practice-done", "role": "checkbox", "title": "Practice done", "x": 40, "y": 170, "w": 0, "h": 0},
            ]
        },
    )
    assert status == 200
    # A control this canvas did not draw, and one with no box, are both not controls.
    assert answer["state"]["canvas"] == []


def test_the_practice_does_not_mark_the_setup_page_as_seen(server: Any) -> None:
    """Finishing the practice is not the first run being over.

    The page exists to get a person to a model and a real task. If the practice marked it
    seen, a person who practised and then closed the window would never be shown where the
    key goes, which is the one thing the practice ends by naming.
    """
    page, url = server
    post(url + "api/practice/canvas", {"controls": canvas()})
    post(url + "api/practice/hold", {"keys": ["Control", "Alt", "Space"], "held_ms": 400})
    for sentence, before, hit, after in (
        ("tick practice done", canvas(), "practice-done", canvas(checked=True)),
        ("type hello into the practice note", canvas(checked=True), "practice-note",
         canvas(checked=True, value="hello")),
        ("press finish practice", canvas(checked=True, value="hello"), "practice-finish",
         canvas(checked=True, value="hello", finished=True)),
    ):
        post(url + "api/practice/say", {"text": sentence, "controls": before})
        post(url + "api/practice/carried", {"hit": hit, "controls": after})
    assert page.practice.done is True
    assert setup.seen() is False


def test_the_first_run_page_offers_the_practice(state_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The card that needs nothing is on the page a person actually lands on.

    Behind `--practice` alone it would be a mode nobody meets: the first run opens this
    page, so this page is where the practice has to be offered.
    """
    from argparse import Namespace

    from drishti.client import __main__ as entry

    # _open_setup starts the server and returns; the caller shows it, and the surface is
    # the panel first with a tab only as the fallback. Asserting that a tab opened here
    # would be asserting the defect he photographed - a fresh install putting setup in a
    # browser beside the icon.
    opened: list[str] = []
    monkeypatch.setattr(setup, "open_page", lambda url: opened.append(url) or False)
    box: dict[str, Any] = {}
    page = entry._open_setup(Namespace(url="ws://127.0.0.1:8765/v1/session", mode="drive"), box)
    try:
        assert not opened, "a tab opened at startup; the surface belongs to the caller"
        assert page.state()["practice"]["available"] is True
        assert box["practice"] is not None
        # And the page it serves carries the card and the way in.
        with urllib.request.urlopen(page.url(), timeout=5) as answer:
            body = answer.read().decode("utf-8")
        assert "Try it now" in body
        with urllib.request.urlopen(page.url() + "practice", timeout=5) as answer:
            assert answer.status == 200
    finally:
        page.stop()


# ------------------------------------------------------------- the entry point


def run_practice(state: Path, *extra: str) -> subprocess.Popen[str]:
    """`--practice` as a person or a runner starts it, with its own profile."""
    env = dict(os.environ)
    env["DRISHTI_STATE_DIR"] = str(state)
    env["PYTHONPATH"] = os.pathsep.join(
        [str(Path(__file__).resolve().parents[1] / "src"), env.get("PYTHONPATH", "")]
    )
    for vendor in ("OPENROUTER_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
        env.pop(vendor, None)
    return subprocess.Popen(
        [sys.executable, "-m", "drishti.client", "--practice", "--no-open", *extra],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )


def base_from(process: subprocess.Popen[str]) -> str:
    """The address the command prints before it waits, without the page's own name.

    It prints the page, because that is what a person opens. The API the page reports on
    lives beside it, so the base is the same address with `practice` off the end.
    """
    assert process.stdout is not None
    seen: list[str] = []
    for _ in range(50):
        line = process.stdout.readline()
        if not line:
            break
        seen.append(line.rstrip())
        if line.startswith("practice: "):
            page = line[len("practice: ") :].strip()
            assert page.endswith("/practice"), page
            return page[: -len("practice")]
    # What the child actually said, because it said it and then this threw it away: a
    # red that reads "never printed its practice address" when the child had printed a
    # traceback is the same defect as a diagnostic that cannot say what it saw.
    raise AssertionError(
        "the command never printed its practice address; it said:\n" + ("\n".join(seen) if seen else "(nothing at all)")
    )


def test_the_practice_flag_opens_a_page_and_exits_zero_when_it_is_finished(state_dir: Path) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    process = run_practice(state_dir, "--seconds", "60")
    try:
        url = base_from(process)
        post(url + "api/practice/canvas", {"controls": canvas()})
        post(url + "api/practice/hold", {"keys": ["Control", "Alt", "Space"], "held_ms": 400})
        for sentence, before, hit, after in (
            ("tick practice done", canvas(), "practice-done", canvas(checked=True)),
            ("type hello into the practice note", canvas(checked=True), "practice-note",
             canvas(checked=True, value="hello")),
            ("press finish practice", canvas(checked=True, value="hello"), "practice-finish",
             canvas(checked=True, value="hello", finished=True)),
        ):
            post(url + "api/practice/say", {"text": sentence, "controls": before})
            post(url + "api/practice/carried", {"hit": hit, "controls": after})
        assert process.wait(timeout=30) == 0
    finally:
        if process.poll() is None:
            process.kill()
    written = json.loads((state_dir / "practice.json").read_text(encoding="utf-8"))
    assert written["done"] is True


def test_the_practice_flag_exits_eleven_when_nothing_happened(state_dir: Path) -> None:
    """A practice that ran out of time is not a pass with a slow time."""
    state_dir.mkdir(parents=True, exist_ok=True)
    process = run_practice(state_dir, "--seconds", "1")
    try:
        base_from(process)
        assert process.wait(timeout=30) == 11
    finally:
        if process.poll() is None:
            process.kill()
