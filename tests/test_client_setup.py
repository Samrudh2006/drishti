"""The first run: what it reads, what it offers, and the door it is served behind.

Three kinds of claim are held down here, and each is one a first run gets wrong in
a way nobody notices until a stranger is staring at it:

* the model line is a reading. A key in the environment makes it ready and its
  value never appears; no key and no local server makes it say so and name both
  free ways; a local server that is running but not configured is offered, not
  claimed.
* the one thing written to disk is `local_llm`, which is a model name. It goes
  above the first table header, it replaces rather than duplicates, and a config
  that does not parse is left alone with a sentence instead of being clobbered.
* the page is this PC's. A wrong token gets nothing, a Host that is not loopback
  gets nothing, and the only way words reach the session is the one endpoint that
  was given a session to reach.
"""

from __future__ import annotations

import io
import json
import threading
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from drishti import config as config_module
from drishti.client import setup
from drishti.engine import local_llm


class Found:
    """What `local_llm.probe` answers, without a server anywhere."""

    def __init__(self, server: str, models: tuple[str, ...] = ()) -> None:
        self.server = server
        self.models = models


@pytest.fixture(autouse=True)
def state_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Every test writes its marker and config into its own folder, never a profile."""
    monkeypatch.setenv("DRISHTI_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("DRISHTI_HOME", str(tmp_path / "config"))
    return tmp_path


def cfg_with_key(vendor: str = "openrouter", env: str = "DRISHTI_TEST_KEY") -> config_module.Config:
    cfg = config_module.Config()
    cfg.key_envs = {vendor: [env]}
    return cfg


def no_local(spec: str, cfg: Any) -> Found:
    return Found("not installed")


# ------------------------------------------------------------------ the model


def test_a_key_makes_the_model_ready_and_the_key_is_never_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRISHTI_TEST_KEY", "sk-or-this-value-must-not-travel")
    found = setup.detect(cfg_with_key(), probe=no_local)
    assert found.ready and found.kind == "key"
    assert "DRISHTI_TEST_KEY" in found.detail
    shown = json.dumps(found.as_dict())
    assert "sk-or-this-value-must-not-travel" not in shown


def test_nothing_at_all_says_so_and_the_page_names_both_free_ways() -> None:
    found = setup.detect(config_module.Config(), probe=no_local)
    assert not found.ready and found.kind == "none"
    assert "no key" in found.detail
    # The page carries the two ways without asking anyone to open a terminal: a button
    # that downloads the model, and a box that takes a key. The old page carried
    # `ollama pull ...` and `setx ...` for a person to copy into a shell, which is the
    # first minute this page is supposed to remove.
    assert "ollama pull" not in setup.PAGE
    assert "setx " not in setup.PAGE
    assert "Check your model’s price" in setup.PAGE
    assert "Download the model" in setup.PAGE and "Use this key" in setup.PAGE


def test_a_running_local_model_is_automatic_unless_fallback_is_disabled() -> None:
    def running(spec: str, cfg: Any) -> Found:
        return Found("ready", ("qwen3-vl:8b",)) if spec.startswith("ollama:") else Found("not installed")

    cfg = config_module.Config()
    found = setup.detect(cfg, probe=running)
    assert found.ready and found.kind == "local"
    assert found.source == "ollama:qwen3-vl:8b" and not found.offer
    assert "without a key or restart" in found.detail
    assert cfg.local_llm == "", "automatic selection does not write config"

    cfg.local_when_no_key = False
    found = setup.detect(cfg, probe=running)
    assert not found.ready
    assert found.offer == "ollama:qwen3-vl:8b"
    assert "reopen" in found.detail


def test_detecting_ollama_does_not_choose_its_first_text_only_model() -> None:
    def probe(spec: str, cfg: Any) -> Found:
        models = ("gemma3:1b", "qwen3:4b", "qwen3-vl:8b", "qwen3-vl:2b")
        return Found("ready", models) if spec.startswith("ollama:") else Found("not installed")

    # The first-run series made the local model auto-select, so the model it chose
    # lands in `source` when it is being used and in `offer` when it is not. What this
    # test is about is which model was chosen, not which field carries it.
    found = setup.detect(config_module.Config(), probe=probe)
    # The tier's own recommendation, not setup.LOCAL_MODEL: the model this picks has to be
    # one that can read a picture, and the fresh-install default is a separate question
    # that is still open (see model_defaults.DEFAULT_MODEL).
    assert (found.source or found.offer) == f"ollama:{local_llm.tier_for(None).models[0]}"


def test_ollama_answering_without_vision_models_does_not_read_as_absent() -> None:
    def probe(spec: str, cfg: Any) -> Found:
        return Found("ready", ("qwen3:4b",)) if spec.startswith("ollama:") else Found("not installed")

    result = setup.detect(config_module.Config(), probe=probe)
    assert not result.ready and not result.offer
    # The sentence now names the Download action and says Practice needs no model, so a
    # person with no key is not sent to install one to try the product.
    assert "Ollama is open" in result.detail
    assert "Download" in result.detail and "Practice works without" in result.detail


def test_a_configured_local_model_that_answers_is_ready() -> None:
    cfg = config_module.Config()
    cfg.local_llm = "ollama:qwen3-vl:8b"

    def running(spec: str, cfg: Any) -> Found:
        return Found("ready", ("qwen3-vl:8b", "other:latest"))

    found = setup.detect(cfg, probe=running)
    assert found.ready and found.kind == "local"
    assert "qwen3-vl:8b" in found.label


def test_a_configured_local_model_that_is_not_running_falls_through_to_the_truth() -> None:
    cfg = config_module.Config()
    cfg.local_llm = "ollama:qwen3-vl:8b"
    found = setup.detect(cfg, probe=no_local)
    assert not found.ready
    assert found.kind == "none"


def test_a_probe_that_raises_is_a_no_not_a_crash() -> None:
    def broken(spec: str, cfg: Any) -> Found:
        raise RuntimeError("connection refused")

    found = setup.detect(config_module.Config(), probe=broken)
    assert not found.ready


# ------------------------------------------------------- saving a local choice


def test_save_puts_the_line_above_the_first_table() -> None:
    path = Path(setup.config_module.config_dir()) / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('[provider]\nbrain = "openrouter:google/gemma-4-31b-it:free"\n', encoding="utf-8")
    setup.save_local_model("ollama:qwen3-vl:8b", path)
    parsed = tomllib.loads(path.read_text(encoding="utf-8"))
    assert parsed["local_llm"] == "ollama:qwen3-vl:8b"
    assert parsed["provider"]["brain"] == "openrouter:google/gemma-4-31b-it:free"


def test_save_replaces_an_existing_line_instead_of_duplicating_it() -> None:
    path = Path(setup.config_module.config_dir()) / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('local_llm = "ollama:old:1b"\n\n[provider]\nbrain = "fake:demo"\n', encoding="utf-8")
    setup.save_local_model("ollama:qwen3-vl:8b", path)
    text = path.read_text(encoding="utf-8")
    assert text.count("local_llm") == 1
    assert tomllib.loads(text)["local_llm"] == "ollama:qwen3-vl:8b"


def test_save_creates_the_file_when_there_is_none() -> None:
    path = Path(setup.config_module.config_dir()) / "config.toml"
    setup.save_local_model("ollama:qwen3-vl:8b", path)
    assert tomllib.loads(path.read_text(encoding="utf-8"))["local_llm"] == "ollama:qwen3-vl:8b"


def test_save_refuses_a_file_it_cannot_parse_and_leaves_it_alone() -> None:
    path = Path(setup.config_module.config_dir()) / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    broken = 'local_llm = "unterminated\n[provider\n'
    path.write_text(broken, encoding="utf-8")
    with pytest.raises(ValueError) as raised:
        setup.save_local_model("ollama:qwen3-vl:8b", path)
    assert "left alone" in str(raised.value)
    assert path.read_text(encoding="utf-8") == broken


# ------------------------------------------------------------------ the door


class FakePhones:
    def __init__(self) -> None:
        self.begins = 0

    def begin(self) -> None:
        self.begins += 1

    def state(self) -> dict[str, Any]:
        return {"started": self.begins > 0, "url": "http://192.0.2.5:8787", "paired": False}

    def stop(self) -> None:
        return


# Whether the local model exists, for the fixture below. A switch and not a count of
# readings: `detect()` probes twice per call, and the server takes its readings on a
# background thread as well as on a press, so "the third probe is ready" made every test's
# answer depend on how many times the product happened to read before the request arrived.
# That is what turned `test_a_press_alone_does_not_finish_the_first_run` red on the Windows
# runner at 720259e1 - the press's own reading was the second `detect()` call there, so the
# fixture answered "ready" and the page reported a first run as finished. The product was
# right; the fixture was lying on a schedule.
READY = {"on": False}


@pytest.fixture(autouse=True)
def _local_model_absent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    READY["on"] = False


@pytest.fixture()
def server(monkeypatch: pytest.MonkeyPatch) -> Any:
    said: list[str] = []
    phones = FakePhones()
    probes: list[str] = []

    def probe(spec: str, cfg: Any) -> Found:
        probes.append(spec)
        if READY["on"]:
            return Found("ready", ("qwen3-vl:8b",))
        return Found("not installed")

    page = setup.SetupServer(
        cfg=config_module.Config(),
        probe=probe,
        phones=phones,  # type: ignore[arg-type]
        say=lambda text: said.append(text) or (True, ""),
        task=lambda: {"tasks": [{"title": "open Notepad", "state": "done"}], "said": ["done"], "errors": []},
        token="a-token-for-this-run",
    )
    url = page.start()
    try:
        yield page, url, said, phones
    finally:
        page.stop()


def get(url: str, *, headers: dict[str, str] | None = None) -> tuple[int, str]:
    request = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:
            return answer.status, answer.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def post(
    url: str, body: dict[str, Any] | None = None, *, headers: dict[str, str] | None = None
) -> tuple[int, dict[str, Any]]:
    data = json.dumps(body or {}).encode()
    request = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json", **(headers or {})}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:
            return answer.status, json.loads(answer.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def test_the_page_is_served_under_this_run_s_token(server: Any) -> None:
    page, url, _, _ = server
    code, body = get(url)
    assert code == 200 and "Ctrl" in body and "first task" in body
    wrong = url.replace(page.token, "another-token")
    assert get(wrong)[0] == 404


def test_a_request_from_another_host_is_refused(server: Any) -> None:
    _, url, _, _ = server
    code, body = get(url, headers={"Host": "evil.example"})
    assert code == 403
    assert "not to another machine" in body


def test_state_reports_the_session_and_the_model(server: Any) -> None:
    page, url, _, _ = server
    code, payload = get(url + "api/state")
    assert code == 200
    state = json.loads(payload)
    assert state["hotkey"] == ["Ctrl", "Alt", "Space"]
    assert state["model"]["ready"] is False
    assert state["task"]["tasks"][0]["state"] == "done"


def test_check_again_reads_the_machine_a_second_time(server: Any) -> None:
    _, url, _, _ = server
    first = json.loads(get(url + "api/state")[1])["model"]
    assert first["ready"] is False and first["offer"] == ""
    # The local server appears between the two readings, on purpose: the point of the press
    # is that it reads again rather than answering from what the page already had.
    READY["on"] = True
    code, payload = post(url + "api/check")
    assert code == 200
    second = payload["state"]["model"]
    assert second["source"] == "ollama:qwen3-vl:8b", "the second reading found the local server"
    assert second["ready"] is True and not second["offer"], "no config save or restart is needed"


def test_the_page_can_save_a_local_model(server: Any, state_dir: Path) -> None:
    _, url, _, _ = server
    code, payload = post(url + "api/use-local", {"spec": "ollama:qwen3-vl:8b"})
    assert code == 200 and payload["saved"] is True
    saved = tomllib.loads(Path(payload["path"]).read_text(encoding="utf-8"))
    assert saved["local_llm"] == "ollama:qwen3-vl:8b"


def test_words_reach_the_session_and_an_empty_box_does_not(server: Any) -> None:
    _, url, said, _ = server
    code, payload = post(url + "api/say", {"text": "open Notepad and type hello"})
    assert code == 200 and payload["accepted"] is True
    assert said == ["open Notepad and type hello"]
    code, payload = post(url + "api/say", {"text": "   "})
    assert code == 400 and payload["accepted"] is False
    assert said == ["open Notepad and type hello"]


def test_the_phone_server_starts_on_the_press_and_not_before(server: Any) -> None:
    page, url, _, phones = server
    assert json.loads(get(url + "api/state")[1])["phone"]["started"] is False
    post(url + "api/phone")
    assert phones.begins == 1
    assert json.loads(get(url + "api/state")[1])["phone"]["started"] is True


def test_a_press_alone_does_not_finish_the_first_run(server: Any) -> None:
    """The page closes; the first run does not finish. Only a request that worked does."""
    page, url, _, _ = server
    assert setup.seen() is False
    code, payload = post(url + "api/done")
    assert code == 200
    assert payload["done"] is False, "a press marked the first run finished"
    assert payload["closed"] is True, "the page cannot be closed"
    assert payload["blocked_by"] == "A model to think with"
    assert setup.seen() is False, "the marker was written by a click"
    assert page.state()["closed"] is True and page.state()["done"] is False


def test_a_body_that_is_not_json_is_ignored_rather_than_guessed(server: Any) -> None:
    _, url, said, _ = server
    request = urllib.request.Request(
        url + "api/say", data=b"text=open+Notepad", headers={"Content-Type": "text/plain"}, method="POST"
    )
    with pytest.raises(urllib.error.HTTPError) as raised:
        urllib.request.urlopen(request, timeout=5)
    assert raised.value.code == 400
    assert said == []


# ----------------------------------------------------------- the first task


def test_the_request_body_is_read_even_when_it_is_not_json() -> None:
    """The body is drained before the reply, because a body left in the socket is a reset.

    Measured on main at `31da98f8`, windows-shard 3: the endpoint answered 400 to a
    non-JSON body and the client saw `ConnectionAbortedError: [WinError 10053]` instead.
    This server closes the connection after every reply (`_send`), so a body it did not
    read makes that close a reset on Windows, and the reset throws away the reply the
    client was waiting for. The handler used to return before reading it.

    The assertion is on the stream's own position: the bytes are gone from the socket.
    """
    body = b"text=open+Notepad"
    stream = io.BytesIO(body)
    assert setup._read_body(stream, len(body), "text/plain") == {}
    assert stream.tell() == len(body), "the body was left in the socket for the next request line to read"

    json_body = b'{"text": "open Notepad"}'
    json_stream = io.BytesIO(json_body)
    assert setup._read_body(json_stream, len(json_body), "application/json") == {"text": "open Notepad"}
    assert json_stream.tell() == len(json_body)


def test_task_state_is_the_sessions_own_record() -> None:
    class Report:
        tasks = [{"title": "open Notepad", "state": "done"}, {"title": "type", "state": "active"}, "not a task"]
        said = ["opened Notepad"]
        errors: list[Any] = [{"message": "nothing"}]

    snapshot = setup.task_state(Report())
    assert [task["state"] for task in snapshot["tasks"]] == ["done", "active"]
    assert snapshot["said"] == ["opened Notepad"]
    assert snapshot["errors"] == ["nothing"]


def test_a_report_with_nothing_in_it_is_empty_not_a_crash() -> None:
    snapshot = setup.task_state(None)
    # `closed` is in every branch of `task_state` since the lost-connection work: a row
    # whose key is missing is a page that throws instead of a page that fills in, and
    # the page reads `task.closed` on every answer it draws.
    assert snapshot == {"status": "starting", "tasks": [], "said": [], "errors": [], "closed": ""}
    assert setup.task_state(object())["status"] == "unread"


def test_a_session_that_lost_its_connection_is_not_still_starting() -> None:
    """A session whose socket is gone is not starting: it ended, and the page said it hadn't.

    The person started a request, the connection dropped, and the last card sat on "The
    task session is still starting." forever - a spinner for a process that was already
    over. The client's report already records why the session stopped; the card reads it.
    """

    class Report:
        tasks: list[Any] = []
        said: list[Any] = []
        errors: list[Any] = []
        closed = "channel error (the socket closed while a request was in flight)"

    snapshot = setup.task_state(Report())
    assert snapshot["status"] == "not_connected"
    assert "channel error" in snapshot["closed"]

    step = [s for s in setup.steps(setup.Model(kind="none", label="", detail=""), snapshot, "act") if s.key == setup.TASK_STEP][0]
    assert "lost the connection" in step.evidence
    assert "still starting" not in step.evidence


def test_a_finished_session_is_not_reported_as_a_lost_one() -> None:
    class Report:
        tasks = [{"title": "open Notepad", "state": "done"}]
        said: list[Any] = []
        errors: list[Any] = []
        closed = "done (the brain closed the session after the last task finished)"

    snapshot = setup.task_state(Report())
    assert snapshot["status"] == "available"
    assert snapshot["closed"] == ""


def test_the_first_task_area_renders_a_lost_connection_instead_of_a_spinner() -> None:
    from drishti.client import setup_page

    page = setup_page.PAGE
    assert 't.status === "not_connected"' in page
    assert "lost the connection to this session" in page


def test_the_opened_setup_page_reads_the_client_report_and_quits_the_client(monkeypatch: Any) -> None:
    from drishti.client import __main__ as entry
    from drishti.client.app import Client

    monkeypatch.setattr(setup, "detect", lambda *a, **kw: setup.Model("local", "local model", "ready"))
    monkeypatch.setattr(setup, "local_state", lambda *a, **kw: {})
    monkeypatch.setattr(setup.readiness, "pieces", lambda: [])
    args = entry.parse([])
    box: dict[str, Any] = {}
    page = entry._open_setup(args, box)
    try:
        url = page.url()
        assert page.state()["task"]["status"] == "starting"
        client = Client(args.url)
        box["client"] = client
        empty = page.state()["task"]
        assert empty["status"] == "available" and not empty["tasks"]
        client.report.tasks.append({"title": "open Notepad and type hello", "state": "done"})
        client.report.errors.append({"message": "A window could not be read."})
        state = json.loads(get(url + "api/state")[1])
        assert state["complete"] is True
        # The id rides each row because the row's own buttons send it back: a dismiss
        # that matched on a title could dismiss the wrong task.
        assert state["task"]["tasks"] == [{"task_id": None, "title": "open Notepad and type hello", "state": "done"}]
        assert state["task"]["errors"] == ["A window could not be read."]
        assert post(url + "api/quit")[1]["accepted"] is True
        assert client._quit_requested.is_set()
        monkeypatch.setattr(client, "report", object())
        assert page.state()["task"]["status"] == "unread"
        assert not page.state()["complete"]
    finally:
        page.stop()


# ------------------------------------------------------------ the entry point


def test_the_first_run_no_longer_stretches_the_life_of_the_client() -> None:
    """The page used to set the run to thirty minutes. The lifetime is the client's.

    A fresh install got half an hour because a page was open, and the icon went with it;
    the same install on its second launch got thirty seconds. Neither number is the
    client's, and the page is not allowed to set one.
    """
    from drishti.client import __main__ as entry

    plain = entry.parse([])
    assert plain.seconds is None and plain.seconds_default is True
    given = entry.parse(["--seconds", "5"])
    assert given.seconds == 5.0 and given.seconds_default is False
    assert not hasattr(entry, "SETUP_SECONDS")


def test_the_page_and_the_client_are_served_from_one_lifetime() -> None:
    """A stopped page stops listening: the port it had refuses connections afterwards."""
    page = setup.SetupServer(token="t", probe=no_local, cfg=config_module.Config())
    url = page.start()
    assert get(url)[0] == 200
    page.stop()
    with pytest.raises(urllib.error.URLError):
        get(url)


# ------------------------------------------------- the mode a launch runs as


def test_a_bare_launch_is_a_double_click_and_runs_drive() -> None:
    """Shape 2: nothing named at all means somebody double-clicked something."""
    from drishti.client import __main__ as entry

    args = entry.parse([])
    assert args.mode_given is False and args.target_app == ""
    assert entry.mode_for(args, can_drive=True) == "drive"


def test_a_machine_that_cannot_drive_comes_up_in_dry_run_instead() -> None:
    """Shape 2 on a box with no actor: still not a refusal, and still honest."""
    from drishti.client import __main__ as entry

    assert entry.mode_for(entry.parse([]), can_drive=False) == "dry-run"


def test_an_explicit_background_mode_is_kept_and_still_refuses() -> None:
    """Shape 3: the refusal that is right stays reachable, with its own sentence."""
    import asyncio

    from drishti.client import __main__ as entry, trouble
    from drishti.client.app import Client
    from drishti.client.dispatch import Dispatcher

    args = entry.parse(["--mode", "background"])
    assert args.mode_given is True
    assert entry.mode_for(args, can_drive=True) == "background"

    client = Client(
        "ws://127.0.0.1:1/v1/session",
        mode="background",
        platform="linux",
        dispatcher=Dispatcher(actor=object(), mode="background"),
    )
    with pytest.raises(trouble.Refused) as raised:
        asyncio.run(client.open())
    assert raised.value.status == 1
    assert raised.value.sentence.startswith("Background mode acts on one app and none was named")


def test_naming_an_app_keeps_background_because_that_is_what_it_means() -> None:
    from drishti.client import __main__ as entry

    args = entry.parse(["--target-app", "Notepad"])
    assert args.mode_given is False and args.target_app == "Notepad"
    assert entry.mode_for(args, can_drive=True) == "background"


def test_an_explicit_mode_is_never_overridden() -> None:
    from drishti.client import __main__ as entry

    for mode in ("dry-run", "drive", "guide"):
        args = entry.parse(["--mode", mode])
        assert entry.mode_for(args, can_drive=True) == mode
        assert entry.mode_for(args, can_drive=False) == mode


def test_the_page_says_what_this_run_does_and_what_cannot_run_yet() -> None:
    """The hero has three states, one sentence each, and they must not contradict.

    "Nothing can run yet: it has no model" over a card that has just found a local
    model is the copy defect this pins: a model that is here and not selected is
    neither "nothing" nor "ready".
    """
    assert "This run can make a plan, but will not click or type in other apps." in setup.PAGE
    assert "A task on your desktop needs one, below." in setup.PAGE
    assert "Found a model on this PC." in setup.PAGE
    assert "Model ready. Type a task below." in setup.PAGE
    assert "Checking voice setup" in setup.PAGE


def test_speech_routes_use_the_brains_report_and_the_configured_stt_key(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = config_module.Config()
    cfg.key_envs = {"openai": ["DRISHTI_TEST_SPEECH_KEY"]}
    exe = Path("C:/Programs/Drishti/drishti/drishti.exe")
    checked: list[Path | None] = []

    def not_installed(path: Path | None) -> list[str]:
        checked.append(path)
        return ["parakeet:v3 missing", "whisper:small missing"]

    missing = setup.speech_state(cfg, read=not_installed, exe=exe)
    assert checked == [exe]
    assert missing["kind"] == "needs-model"
    assert "You can type now" in missing["detail"]
    # The model the page offers is the one the brain prefetches and the one that hears
    # Telugu (session_build._prefetch, evals/stt/RESULTS.md): it used to offer
    # parakeet:v3, 670 MB, which cannot hear Telugu at all, on a Telugu-first product.
    assert missing["command"].endswith("speech-model install swanada:te")
    assert missing["fetch"] == "swanada:te"
    assert "186 MB" in missing["detail"]
    local = setup.speech_state(cfg, read=lambda _: ["whisper:small ready", "parakeet:v3 ready"])
    assert local["kind"] == "local"
    # The sentence is for a person, so it says where speech runs and that it needs no key.
    # It used to name the internal spec - "Voice uses swanada:te on this PC" - and a model
    # name is not something a person who double-clicked an installer can act on.
    assert "runs on this PC" in local["detail"], local["detail"]
    assert "no key" in local["detail"], local["detail"]
    for spec in ("parakeet:v3", "whisper:small", "swanada:te"):
        assert spec not in local["detail"], f"{spec!r} is an internal name on a screen for a person: {local['detail']}"
    assert "command" not in local
    monkeypatch.setenv("DRISHTI_TEST_SPEECH_KEY", "test-only-not-a-real-key")
    hosted = setup.speech_state(cfg, read=not_installed)
    assert hosted["kind"] == "hosted"
    assert "OpenAI is set up for voice" in hosted["detail"]
    assert checked == [exe]  # the hosted route did not need a local check
    assert "test-only" not in str(hosted)


def test_an_unread_speech_route_never_claims_voice_is_off_or_ready() -> None:
    cfg = config_module.Config()
    assert setup.speech_state(cfg, read=lambda _: [])["kind"] == "unread"
    assert setup.speech_state(cfg, read=lambda _: ["needs-runtime", "parakeet:v3 missing"])["kind"] == "unavailable"


def test_a_local_check_that_could_not_run_says_so_instead_of_no_model() -> None:
    """A broken probe is a sentence on the page, not a quiet "no model yet"."""

    def broken(spec: str, cfg: Any) -> Found:
        raise ImportError("no module named 'engine'")

    found = setup.detect(config_module.Config(), probe=broken)
    assert not found.ready
    assert "could not run" in found.detail and "ImportError" in found.detail


def test_a_server_stopped_with_a_request_in_flight_answers_it_and_leaves_no_thread() -> None:
    """The teardown that aborted a release build: a live request, then stop().

    On the Windows runner the interpreter aborted inside a garbage collection on the
    setup server's own thread, with a test's request still waiting for its answer:
    `Windows fatal exception: code 0x80000003`, no failing test, the whole job red. The
    server was closed and dropped while the thread answering that request was still
    reading from its socket, because the handler threads were daemons that nothing joined.

    This is that shape, made deterministic. The handler holds the request open for a
    moment; stop() is called while it is in flight. At return the handler must have
    sent the response and no server thread may still be running. The separate test
    client still needs to be joined before inspecting what it read.
    """
    import threading
    from http.server import BaseHTTPRequestHandler

    holding = threading.Event()
    entered = threading.Event()
    sent = threading.Event()

    class Slow(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
            entered.set()
            holding.wait(5.0)
            body = b"answered"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            sent.set()

        def log_message(self, *_args: Any) -> None:
            return None

    page = setup.SetupServer(cfg=config_module.Config(), token="t", probe=lambda *_a, **_k: None)
    page._handler = lambda: Slow  # type: ignore[method-assign]
    url = page.start()
    answer: list[tuple[int, str]] = []

    client = threading.Thread(target=lambda: answer.append(get(url)), name="test-client")
    client.start()
    timer = threading.Timer(0.6, holding.set)
    try:
        assert entered.wait(5.0), "the request never reached the handler"
        # The request is answered 0.6 s from now; stop() is called straight away.
        timer.start()
        page.stop()
        assert sent.is_set(), "stop() returned before the in-flight handler sent its answer"
        left = [thread.name for thread in threading.enumerate() if thread.name.startswith("drishti-setup")]
        assert not left, f"a server thread outlived the stop: {left}"
    finally:
        holding.set()
        page.stop()
        timer.cancel()
        if timer.ident is not None:
            timer.join(5.0)
        client.join(5.0)
    assert not client.is_alive(), "the test client did not finish reading the server response"
    assert answer == [(200, "answered")], answer


def test_answering_a_request_does_not_make_a_thread() -> None:
    """The request path must not create threads: that is where the abort came from.

    `socketserver` made a `threading.Thread` for every request, and `Thread.__init__`
    registers itself in `threading._dangling`; a collection that faulted under that
    weak-set add aborted the interpreter on the Windows runner, with a request still
    waiting for its answer. So: no thread may appear between the moment before a request
    and the moment the handler is running it.
    """
    import threading
    from http.server import BaseHTTPRequestHandler

    seen: list[set[str]] = []

    class Watching(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
            seen.append({thread.name for thread in threading.enumerate()})
            body = b"answered"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args: Any) -> None:
            return None

    page = setup.SetupServer(cfg=config_module.Config(), token="t", probe=lambda *_a, **_k: None)
    page._handler = lambda: Watching  # type: ignore[method-assign]
    url = page.start()
    try:
        before = {thread.name for thread in threading.enumerate()}
        assert get(url)[0] == 200
    finally:
        page.stop()
    assert seen, "the request never reached the handler"
    appeared = seen[0] - before
    assert not appeared, f"answering a request made a thread: {sorted(appeared)}"


def test_the_handlers_are_made_once_when_the_server_starts() -> None:
    """Thread creation belongs at the start, not on the request path.

    The abort that followed the teardown fix faulted inside a garbage collection under
    `_weakrefset.add` in `threading.Thread.__init__`, called from
    `socketserver.process_request`: the server was making a thread for every request. The
    pool is made once, so a request must not add one, and none may outlive the stop.
    """
    import threading

    page = setup.SetupServer(cfg=config_module.Config(), token="t", probe=lambda *_a, **_k: None)
    url = page.start()
    try:
        handlers = [t.name for t in threading.enumerate() if t.name.startswith("drishti-setup-handler")]
        assert len(handlers) == setup._ThreadedServer.POOL_SIZE, handlers
        for _ in range(3):
            assert get(url)[0] == 200
        again = [t.name for t in threading.enumerate() if t.name.startswith("drishti-setup-handler")]
        assert len(again) == setup._ThreadedServer.POOL_SIZE, again
    finally:
        page.stop()
    left = [t.name for t in threading.enumerate() if t.name.startswith("drishti-setup")]
    assert not left, f"a server thread outlived the stop: {left}"


def test_two_requests_in_flight_at_once_are_both_answered_and_no_thread_outlives_the_stop() -> None:
    """Two requests inside the handlers at the same moment, both answered, pool gone after.

    The pool has to be wide enough that the page's own fetches do not queue behind each
    other, and the drain has to wait for all of them rather than the one it saw first.
    """
    import threading
    import time
    from http.server import BaseHTTPRequestHandler

    holding = threading.Event()
    both_inside = threading.Event()
    lock = threading.Lock()
    inside = 0

    class Slow(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
            nonlocal inside
            with lock:
                inside += 1
                if inside == 2:
                    both_inside.set()
            holding.wait(5.0)
            body = b"answered"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args: Any) -> None:
            return None

    page = setup.SetupServer(cfg=config_module.Config(), token="t", probe=lambda *_a, **_k: None)
    page._handler = lambda: Slow  # type: ignore[method-assign]
    url = page.start()
    answers: list[tuple[int, str]] = []
    clients = [
        threading.Thread(target=lambda: answers.append(get(url)), name=f"test-client-{index}") for index in range(2)
    ]
    for client in clients:
        client.start()
    assert both_inside.wait(5.0), "the two requests were not inside a handler at the same time"
    began = time.monotonic()
    holding.set()
    for client in clients:
        client.join(10.0)
    took = time.monotonic() - began
    assert [answer[0] for answer in answers] == [200, 200], answers
    assert [answer[1] for answer in answers] == ["answered", "answered"], answers
    assert took < 5.0, f"the two requests were answered one after the other ({took:.2f}s)"
    page.stop()
    left = [t.name for t in threading.enumerate() if t.name.startswith("drishti-setup")]
    assert not left, f"a server thread outlived the stop: {left}"


def test_a_request_that_arrives_with_every_handler_busy_waits_instead_of_being_refused() -> None:
    """One handler, two requests: the second waits in the queue and is answered.

    A request that has been accepted must not be refused because the pool is full - the
    page would break under its own second click. It waits its turn.
    """
    import threading
    import time
    from http.server import BaseHTTPRequestHandler

    entered = threading.Event()
    holding = threading.Event()
    answers: list[tuple[int, str]] = []

    class Slow(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
            entered.set()
            holding.wait(5.0)
            body = b"answered"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args: Any) -> None:
            return None

    class One(setup._ThreadedServer):
        POOL_SIZE = 1

    httpd = One(("127.0.0.1", 0), Slow)
    serving = threading.Thread(target=httpd.serve_forever, name="drishti-setup-pool-of-one", daemon=True)
    serving.start()
    url = f"http://127.0.0.1:{int(httpd.server_address[1])}/"
    try:
        first = threading.Thread(target=lambda: answers.append(get(url)), name="test-first")
        first.start()
        assert entered.wait(5.0), "the first request never reached the handler"
        second = threading.Thread(target=lambda: answers.append(get(url)), name="test-second")
        second.start()
        deadline = time.monotonic() + 5.0
        while httpd._work.qsize() != 1 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert httpd._work.qsize() == 1, "the second request did not wait in the queue"
        assert answers == [], f"the second request was answered or refused while the handler was busy: {answers}"
        holding.set()
        first.join(10.0)
        second.join(10.0)
        assert [answer[0] for answer in answers] == [200, 200], answers
        assert [answer[1] for answer in answers] == ["answered", "answered"], answers
    finally:
        holding.set()
        httpd.shutdown()
        httpd.server_close()
        httpd.drain(3.0)
        serving.join(3.0)
    left = [t.name for t in threading.enumerate() if t.name.startswith("drishti-setup")]
    assert not left, f"a server thread outlived the drain: {left}"


def test_a_pull_that_cannot_start_says_which_ollama_it_tried(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A WinError with no path is the same wall as a truncated log.

    The two answers to "the download could not start" - ollama is not on this PATH, or it is
    somewhere this process cannot see - are indistinguishable from the exception alone, so the
    sentence carries the path that was resolved, or says there was none.
    """
    from drishti.client import setup as setup_module

    def refuse(argv: list[str]) -> object:
        raise FileNotFoundError(2, "The system cannot find the file specified")

    monkeypatch.setattr(setup_module.shutil, "which", lambda name: None)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    puller = setup_module.Puller(spawn=refuse)
    assert puller.begin("ollama:qwen3-vl:8b") is False
    assert "not on this program's PATH" in puller.error
    assert "start Drishti again" in puller.error, "the sentence has to say what to do about it"

    monkeypatch.setattr(setup_module.shutil, "which", lambda name: r"C:\somewhere\ollama.exe")
    named = setup_module.Puller(spawn=refuse)
    assert named.begin("ollama:qwen3-vl:8b") is False
    assert r"C:\somewhere\ollama.exe" in named.error


def test_the_normal_windows_ollama_install_works_before_path_has_refreshed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = tmp_path / "Programs" / "Ollama" / "ollama.exe"
    expected.parent.mkdir(parents=True)
    expected.touch()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(setup.shutil, "which", lambda name: None)
    monkeypatch.setattr(setup.sys, "platform", "win32")
    called: list[list[str]] = []

    def spawn(argv: list[str]) -> Any:
        from types import SimpleNamespace

        called.append(argv)
        return SimpleNamespace(stdout=[], wait=lambda: 0)

    pull = setup.Puller(spawn=spawn)
    assert pull.begin(setup.LOCAL_MODEL)
    assert called == [[str(expected), "pull", setup.LOCAL_MODEL.removeprefix("ollama:")]]
    assert pull._thread is not None
    pull._thread.join(2)
    assert pull.state == "done"


def test_the_page_poll_takes_no_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    """`snapshot` is what a page request gets, and it must measure nothing.

    This is the guarantee the practice page's first answer rests on. Every reading
    behind the page is a measurement of the machine, and two of them start a child
    process - `python -m drishti speech-model status`, and powershell asking WMI for
    the graphics card on Windows. A poll that paid for them is a first-run page that
    goes quiet on the machine that has just booted, which is the one page a person with
    no key and no model has. `state()` still measures, for a caller that asked.
    """

    def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("a page poll took a reading")

    monkeypatch.setattr(setup, "_probe_local", refuse)
    monkeypatch.setattr(setup.readiness, "pieces", refuse)
    monkeypatch.setattr(setup, "speech_status_lines", refuse)

    page = setup.SetupServer(token="t", mode="practice")
    shown = page.snapshot()
    assert shown["model"]["kind"] == "measuring"
    assert shown["machine"]["measuring"] is True
    assert shown["local"]["measuring"] is True
    assert shown["speech"]["measuring"] is True
    # The offer is a record read, not a measurement, so it is in the first answer too.
    assert shown["practice"] == {"available": False}


def test_a_poll_takes_no_memory_or_disk_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Ready screen's numbers are readings of the machine, so a poll may not take them.

    `ready_numbers` answered every request with `memory()`, `free_disk()` and `local()`,
    and a fresh local reading on the poll's own row is what took the "measuring" key off
    it. The test above refuses the three readings that start something; these two are the
    ones nothing was counting, and the press pays for them the same way.
    """

    def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("a page poll took a memory or disk reading")

    monkeypatch.setattr(setup.SetupServer, "memory", refuse)
    monkeypatch.setattr(setup.SetupServer, "free_disk", refuse)

    page = setup.SetupServer(token="t", mode="practice")
    shown = page.snapshot()
    assert shown["ready"] == setup.READY_MEASURING
    assert shown["ready"]["measuring"] is True


def test_a_poll_does_not_wait_for_the_voice_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    """The voice reading holds a lock while it runs, and a poll must not queue behind it.

    `speech()` keeps `_speech_lock` for as long as `speech-model status` takes - twelve
    seconds of bound, on the machine that has just booted. A snapshot that took that
    lock would put the request back behind the measurement it exists to keep out of the
    request, which is the whole point of answering from what has been read.
    """
    gate = threading.Event()
    entered = threading.Event()

    def held(_exe: Path | None) -> list[str]:
        entered.set()
        gate.wait(30)
        return []

    monkeypatch.setattr(setup, "speech_status_lines", held)

    page = setup.SetupServer(token="t", mode="practice")
    url = page.start()
    try:
        # The reading is definitely in progress - it holds the lock - before the poll.
        assert entered.wait(10), "the voice reading never started"
        started = time.monotonic()
        with urllib.request.urlopen(url + "api/state", timeout=5) as answer:
            shown = json.loads(answer.read())
        took = time.monotonic() - started
        assert took < 1.0, f"the poll waited {took:.1f}s behind the voice reading"
        assert shown["speech"]["measuring"] is True
    finally:
        gate.set()
        page.stop()


def test_a_stop_waits_for_the_readings_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    """The readings run off the request path, so the stop has to end them.

    A thread that outlives the stop is reading through objects the caller is about to let
    go, which is the fault the handler pool is joined for. On the Windows runner this
    surfaced as `a server thread outlived the stop: ['drishti-setup-measure']`, on a box
    where a reading runs a subprocess.
    """
    started = threading.Event()
    release = threading.Event()

    page = setup.SetupServer(cfg=config_module.Config(), token="t", probe=lambda *_a, **_k: None)

    def slow() -> None:
        started.set()
        release.wait(10.0)

    monkeypatch.setattr(page, "model", slow)
    page._measure_in_background()
    assert started.wait(5.0), "the readings thread never started"
    timer = threading.Timer(0.3, release.set)
    timer.start()
    try:
        page.stop()
        left = [thread.name for thread in threading.enumerate() if thread.name.startswith("drishti-setup")]
        assert not left, f"a server thread outlived the stop: {left}"
    finally:
        release.set()
        timer.cancel()
        page.stop()


def test_a_dropped_connection_makes_the_first_task_card_say_so(monkeypatch: Any) -> None:
    """From the wire down: the socket dies mid-request, and the card says the connection dropped.

    The unit above proves the card reads the record. This one proves the record is written
    when a connection actually drops, so the two halves are joined by something other than
    my own reading of them: a client whose next read raises, and the page's own state built
    from that client's report.
    """
    import asyncio

    from drishti.client.app import Client

    async def fake_open(self: Client, timeout: float = 10.0) -> dict[str, object]:
        self.report.session = {"brain": "fake"}
        return self.report.session

    reads = {"n": 0}

    async def fake_next(self: Client) -> dict[str, object]:
        reads["n"] += 1
        if reads["n"] == 1:
            return {"type": "computer.commands", "data": {"cmds": []}}
        raise ConnectionResetError("the brain hung up")

    monkeypatch.setattr(Client, "open", fake_open)  # type: ignore[attr-defined]
    monkeypatch.setattr(Client, "_next", fake_next)  # type: ignore[attr-defined]
    from drishti.client import trouble

    client = Client("ws://127.0.0.1:1/v1/session", mode="drive", seconds=5)  # type: ignore[arg-type]
    # A run that loses its connection with a request unfinished does not come back with a
    # report: it raises, so the process can say one sentence and exit with a status. The
    # record on the client is written before it raises, and that record is what the page
    # reads while the process is still up.
    with pytest.raises(trouble.BrainTrouble):
        asyncio.run(client.run())
    assert client.report.closed.startswith("closed:"), client.report.closed
    snapshot = setup.task_state(client.report)
    assert snapshot["status"] == "not_connected", snapshot
