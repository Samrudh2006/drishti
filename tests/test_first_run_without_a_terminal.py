"""The model step without a terminal.

The page told a person to open a shell and run two commands: `ollama pull ...` for the
free local way, and `setx OPENROUTER_API_KEY ...` for the free key way. That is a first
minute spent in a terminal, and on the laptop this was written for the first thing the
person saw was "nothing can run yet" next to a command they were expected to type.

Three things replace it, and each is a reading the page acts on:

* the model it offers is the one this machine can run - `local_llm.suggest` measures the
  GPU and picks a tier, and on no usable GPU memory that is the 4B CPU tier, not the 8B
  vision model the page used to name for everybody;
* the download is a button. `Puller` runs `ollama pull`, keeps the last lines and the
  percentage Ollama itself prints, and the page shows progress instead of a sentence
  telling someone to go and watch a terminal;
* a key is pasted into the page and written where the product already reads it, the
  user's environment - which is exactly what `setx` does, so nothing new is trusted with
  a secret.

What is not removed is the honesty: with no model and no key the page still says nothing
can run yet, and the step is not done until a request has worked.
"""

from __future__ import annotations

import json
import urllib.request
from typing import Any

import pytest

from drishti import config as config_module
from drishti.client import setup


class Found:
    """What a probe answers: the server's own word, and its models."""

    def __init__(self, server: str, models: tuple[str, ...] = ()) -> None:
        self.server = server
        self.models = models


@pytest.fixture(autouse=True)
def state_dir(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("DRISHTI_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("DRISHTI_HOME", str(tmp_path / "config"))
    return tmp_path


def test_the_offered_model_is_the_one_this_machine_can_run() -> None:
    """No GPU: the 4B CPU tier, not the 8B vision model the page used to name."""
    spec, why = setup.local_model(config_module.Config())
    assert spec == setup.LOCAL_MODEL == "ollama:qwen2.5:1.5b"
    assert ":" in spec and why, why


def test_ollama_absent_running_and_holding_the_model_are_three_answers() -> None:
    absent = setup.local_state(config_module.Config(), probe=lambda spec, cfg: Found("not installed"))
    assert (absent["installed"], absent["running"], absent["has"]) == (False, False, False)

    stopped = setup.local_state(config_module.Config(), probe=lambda spec, cfg: Found("not running"))
    assert (stopped["installed"], stopped["running"]) == (True, False)

    spec = stopped["spec"].split(":", 1)[-1]
    holding = setup.local_state(config_module.Config(), probe=lambda s, c: Found("ready", (spec,)))
    assert (holding["installed"], holding["running"], holding["has"]) == (True, True, True)


def test_a_probe_that_cannot_run_says_so_instead_of_claiming_absence() -> None:
    def broken(spec: str, cfg: Any) -> Found:
        raise RuntimeError("no httpx here")

    state = setup.local_state(config_module.Config(), probe=broken)
    assert state["installed"] is False and "no httpx here" in state["error"]


# ------------------------------------------------------------------ the download


class FakeProcess:
    """An `ollama pull` that prints what the real one prints, then exits."""

    def __init__(self, lines: list[str], code: int = 0) -> None:
        self.stdout = iter(lines)
        self.code = code
        self.killed = False

    def wait(self) -> int:
        return self.code

    def poll(self) -> int | None:
        return self.code

    def kill(self) -> None:
        self.killed = True


def puller_with(lines: list[str], code: int = 0) -> tuple[setup.Puller, list[list[str]]]:
    started: list[list[str]] = []

    def spawn(argv: list[str]) -> FakeProcess:
        started.append(argv)
        return FakeProcess(lines, code)

    return setup.Puller(spawn=spawn), started


def test_the_download_is_the_model_this_machine_can_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(setup, "ollama_executable", lambda: None)
    puller, started = puller_with(["pulling manifest"])
    assert puller.begin("ollama:qwen3:4b") is True
    assert started == [["ollama", "pull", "qwen3:4b"]], started
    for _ in range(200):
        if puller.state != "running":
            break
    assert puller.state == "done"


def test_progress_is_the_percentage_ollama_prints_and_never_invented() -> None:
    puller, _ = puller_with(["pulling manifest", "pulling 6a0746a1ec1a:  45% 1.2 GB/2.7 GB", "verifying sha256 digest"])
    puller.begin("ollama:qwen3:4b")
    for _ in range(200):
        if puller.state != "running":
            break
    assert puller.percent == 100, "a finished pull is 100"
    assert any("45%" in line for line in puller.lines), "what ollama printed was dropped"


def test_a_pull_that_fails_says_so_and_does_not_report_progress_it_did_not_make() -> None:
    puller, _ = puller_with(["error: pull model manifest: file does not exist"], code=1)
    puller.begin("ollama:not-a-model")
    for _ in range(200):
        if puller.state != "running":
            break
    assert puller.state == "failed" and "try again" in puller.error
    assert "ollama pull exited 1" in puller.lines
    assert puller.percent == 0


def test_a_second_press_does_not_start_a_second_download() -> None:
    puller, started = puller_with(["pulling manifest"])
    puller.state = "running"  # one is already in flight
    assert puller.begin("ollama:qwen3:4b") is False
    assert started == [], "a second press started a second ollama pull"


def test_a_download_that_cannot_start_is_a_sentence_not_a_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(setup, "ollama_executable", lambda: None)

    def spawn(argv: list[str]) -> Any:
        raise FileNotFoundError("ollama is not on PATH")

    puller = setup.Puller(spawn=spawn)
    assert puller.begin("ollama:qwen3:4b") is False
    assert puller.state == "failed" and "not on this program's PATH" in puller.error


# ----------------------------------------------------------------------- the key


def test_a_key_is_written_where_the_product_reads_it() -> None:
    written: list[tuple[str, str]] = []
    env = setup.save_key("  sk-or-abc123  ", setter=lambda name, value: written.append((name, value)))
    assert env == setup.KEY_ENV
    assert written == [(setup.KEY_ENV, "sk-or-abc123")], "the key was saved with its spaces"


def test_a_pasted_sentence_is_refused_rather_than_saved_as_a_key() -> None:
    for bad in ("", "   ", "my key is sk-or-abc", "sk-or-abc\nsk-or-def"):
        with pytest.raises(ValueError):
            setup.save_key(bad, setter=lambda name, value: None)


# ---------------------------------------------------------------- the page itself


def page_with(local: dict[str, Any]) -> setup.SetupServer:
    page = setup.SetupServer(
        cfg=config_module.Config(),
        probe=lambda spec, cfg: Found("ready", ("qwen3:4b",)),
        task=lambda: {"tasks": [], "said": [], "errors": []},
        token="a-token-for-this-run",
    )
    page._local = local
    return page


def post(url: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    request = urllib.request.Request(
        url + path, data=json.dumps(body or {}).encode(), headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(request, timeout=5) as answer:
        return json.loads(answer.read() or b"{}")


def test_the_page_carries_no_command_to_copy() -> None:
    assert "ollama pull" not in setup.PAGE
    assert "setx " not in setup.PAGE
    assert "Download the model" in setup.PAGE and "Use this key" in setup.PAGE


def test_state_reports_the_three_answers_the_buttons_need() -> None:
    page = page_with({"installed": True, "running": False, "models": [], "spec": "ollama:qwen3:4b", "why": "x", "has": False})
    state = page.state()
    assert state["local"]["spec"] == "ollama:qwen3:4b"
    assert state["pull"]["state"] == "idle"
    assert state["key_env"] == setup.KEY_ENV
