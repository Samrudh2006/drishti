"""The first run moves on when a request worked, not when the page is clicked.

opensky's setup does this and ours did not: its main process calls `setup.ended(kind)`
from `end()`, the one place a request says how it went - "the practice in setup moves on
when a request has worked" - so its setup step advances on a request and never on a
button. Ours advanced on the button, which gets a first run wrong in both directions: a
person who clicks through still does not know whether anything works, and a person whose
first request genuinely worked is still told to keep setting up.

So the page's steps are readings. The model step reads the machine (a key in the
environment, or a local server that answered). The request step reads the session's own
record: a task that ended `done`. The press at the bottom closes the page and nothing
else; the marker that keeps the page from coming back is written only when the steps are
all done, so an unfinished first run returns to the step it is on.

A dry run is the case that would otherwise trap someone: it ends `planned`, never `done`,
and the page would come back for ever for a reason the page cannot fix. A finished plan
counts there, and the page says "planned" rather than "did".
"""

from __future__ import annotations

import json
import urllib.request
from typing import Any

import pytest

from drishti import config as config_module
from drishti.client import setup


class Found:
    def __init__(self, server: str, models: tuple[str, ...] = ()) -> None:
        self.server = server
        self.models = models


def no_local(spec: str, cfg: Any) -> Found:
    return Found("not installed")


@pytest.fixture(autouse=True)
def state_dir(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("DRISHTI_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("DRISHTI_HOME", str(tmp_path / "config"))
    return tmp_path


def report(*tasks: dict[str, str]) -> dict[str, Any]:
    return {"tasks": list(tasks), "said": [], "errors": []}


def page(
    *,
    task: dict[str, Any] | None = None,
    mode: str = "background",
    key: bool = False,
    pieces: list[Any] | None = None,
) -> setup.SetupServer:
    cfg = config_module.Config()
    if key:
        cfg.key_envs = {"openrouter": ["DRISHTI_TEST_KEY"]}
    return setup.SetupServer(
        cfg=cfg,
        probe=no_local,
        task=lambda: task if task is not None else report(),
        mode=mode,
        pieces=(lambda: pieces) if pieces is not None else (lambda: []),
        token="a-token-for-this-run",
    )


class Piece:
    def __init__(self, name: str, ok: bool, detail: str = "") -> None:
        self.name = name
        self.ok = ok
        self.detail = detail

    def line(self) -> str:
        return f"{'ok  ' if self.ok else 'MISS'} {self.name}: {self.detail}"


def post(url: str, path: str) -> dict[str, Any]:
    request = urllib.request.Request(
        url + path, data=b"{}", headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(request, timeout=5) as answer:
        return json.loads(answer.read() or b"{}")


# ------------------------------------------------------- the step that reads the run


def test_a_task_that_ended_done_is_what_makes_the_request_step_done() -> None:
    found = setup.steps(setup.Model("key", "OpenRouter free tier", "a key is set"), report({"title": "open Notepad", "state": "done"}), "background")
    step = {s.key: s for s in found}[setup.TASK_STEP]
    assert step.done is True
    assert "open Notepad" in step.evidence and step.evidence.startswith("did")


def test_a_request_that_has_not_finished_does_not_count() -> None:
    for state in ("active", "queued", "failed", "stopped", "error", ""):
        found = setup.steps(
            setup.Model("key", "a model", "ready"), report({"title": "open Notepad", "state": state}), "background"
        )
        step = {s.key: s for s in found}[setup.TASK_STEP]
        assert step.done is False, state
        assert "no request has finished" in step.evidence.lower()


def test_a_planned_task_counts_in_a_dry_run_and_says_planned() -> None:
    found = setup.steps(setup.Model("key", "a model", "ready"), report({"title": "type hi", "state": "planned"}), "dry-run")
    step = {s.key: s for s in found}[setup.TASK_STEP]
    assert step.done is True
    assert step.evidence == 'planned "type hi"', step.evidence


def test_a_planned_task_is_not_a_worked_request_in_drive_mode() -> None:
    """In drive mode `planned` means a plan is on screen waiting for a go, not a result."""
    found = setup.steps(setup.Model("key", "a model", "ready"), report({"title": "type hi", "state": "planned"}), "drive")
    assert {s.key: s for s in found}[setup.TASK_STEP].done is False


def test_the_model_step_is_a_reading_of_the_machine() -> None:
    ready = setup.steps(setup.Model("key", "OpenRouter free tier", "a key is set in OPENROUTER_API_KEY"), report(), "drive")
    assert {s.key: s for s in ready}[setup.MODEL_STEP].done is True
    missing = setup.steps(setup.Model("none", "no model yet", "no key in the environment"), report(), "drive")
    step = {s.key: s for s in missing}[setup.MODEL_STEP]
    assert step.done is False and "no key" in step.evidence


def test_the_page_is_complete_only_when_every_step_is() -> None:
    both = setup.SetupServer(
        cfg=config_module.Config(),
        probe=no_local,
        task=lambda: report({"title": "open Notepad", "state": "done"}),
        pieces=lambda: [],
    )
    state = both.state()
    assert [step["done"] for step in state["steps"]] == [False, True]
    assert state["complete"] is False


# --------------------------------------------------------- the press, end to end


def test_the_marker_is_written_when_a_request_worked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRISHTI_TEST_KEY", "sk-or-a-key")
    page_ = page(task=report({"title": "open Notepad", "state": "done"}), key=True)
    url = page_.start()
    try:
        assert setup.seen() is False
        payload = post(url, "api/done")
        assert payload["done"] is True and payload["blocked_by"] == ""
        assert setup.seen() is True, "a finished first run wrote no marker: the page comes back"
        assert page_.state()["done"] is True
    finally:
        page_.stop()


def test_a_press_reads_the_model_and_leaves_the_slow_rows_as_they_were(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The close button must not wait on a machine check the page has already shown.

    `api/done` used to answer from `state()`, which takes all four readings, and one of them
    starts a subprocess with a twelve-second bound - so a person closing the page waited on
    a measurement they had not asked for. What a press may read is the model, because that
    reading decides: the first run is complete only when the model step is done, and
    answering "complete" from a reading taken before the person set a key up would write the
    seen-marker for a run that is not finished.
    """
    monkeypatch.setenv("DRISHTI_TEST_KEY", "sk-or-a-key")
    page_ = page(task=report({"title": "open Notepad", "state": "done"}), key=True)
    counted: dict[str, int] = {"model": 0, "machine": 0, "local": 0, "speech": 0}
    real_model = page_.model

    def counted_model(*a: Any, **k: Any) -> Any:
        counted["model"] += 1
        return real_model(*a, **k)

    page_.model = counted_model  # type: ignore[method-assign]
    for name in ("machine", "local", "speech"):
        def counted_reading(*a: Any, _n: str = name, **k: Any) -> Any:
            counted[_n] += 1
            return {"ready": False}
        setattr(page_, name, counted_reading)

    state = page_.for_press()

    assert counted["model"] == 1, counted
    assert counted["machine"] == counted["local"] == counted["speech"] == 0, counted
    assert state["complete"] is True, "the press must still decide from a fresh model reading"
    assert state["speech"] == setup.SPEECH_MEASURING, "an unread row says it has not been read"


def test_a_press_takes_no_memory_or_disk_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    """A press reads the model and nothing else, and the Ready numbers are readings too.

    The count above covers the three rows the page shows; memory and disk are the two the
    Ready card shows, and they are taken the same way. A press that took them would put a
    machine check behind the close button, which is what `for_press` exists to stop.
    """
    monkeypatch.setenv("DRISHTI_TEST_KEY", "sk-or-a-key")
    page_ = page(task=report({"title": "open Notepad", "state": "done"}), key=True)

    def refuse(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("a press took a memory or disk reading")

    page_.memory = refuse  # type: ignore[method-assign]
    page_.free_disk = refuse  # type: ignore[method-assign]

    state = page_.for_press()

    assert state["complete"] is True
    assert state["ready"] == setup.READY_MEASURING


def test_the_marker_is_not_written_when_only_the_page_was_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRISHTI_TEST_KEY", "sk-or-a-key")
    page_ = page(task=report({"title": "open Notepad", "state": "active"}), key=True)
    url = page_.start()
    try:
        payload = post(url, "api/done")
        assert payload["done"] is False
        assert payload["blocked_by"] == "One request that worked", payload["blocked_by"]
        assert setup.seen() is False
        assert page_.state()["closed"] is True
        # The press changed nothing about the steps: they are readings, and the press
        # is not one of them.
        assert [step["done"] for step in page_.state()["steps"]] == [True, False]
    finally:
        page_.stop()


def test_the_second_press_after_the_request_worked_writes_the_marker() -> None:
    """The page is open while the first task runs; the press after it works finishes it."""
    state = {"tasks": [{"title": "open Notepad", "state": "active"}]}
    cfg = config_module.Config()
    cfg.key_envs = {"openrouter": ["DRISHTI_TEST_KEY"]}
    import os

    os.environ["DRISHTI_TEST_KEY"] = "sk-or-a-key"
    try:
        page_ = setup.SetupServer(cfg=cfg, probe=no_local, task=lambda: state, pieces=lambda: [])
        url = page_.start()
        try:
            assert post(url, "api/done")["done"] is False
            assert setup.seen() is False
            state["tasks"].append({"title": "open Notepad", "state": "done"})
            payload = post(url, "api/done")
            assert payload["done"] is True, payload
            assert setup.seen() is True
        finally:
            page_.stop()
    finally:
        os.environ.pop("DRISHTI_TEST_KEY", None)


# ---------------------------------------------------- the machine, as a reading


def test_the_machine_line_names_what_is_missing_without_gating_the_page() -> None:
    page_ = page(pieces=[Piece("microphone", False, "install the 'voice' extra"), Piece("screen capture", True)])
    assert page_.machine() == {"ready": False, "missing": ["MISS microphone: install the 'voice' extra"], "count": 2}


def test_a_machine_with_every_piece_is_ready() -> None:
    page_ = page(pieces=[Piece("screen capture", True, "capture ladder")])
    assert page_.machine()["ready"] is True


def test_a_readiness_check_that_cannot_run_is_not_a_ready_machine() -> None:
    broken = setup.SetupServer(
        cfg=config_module.Config(), probe=no_local, task=lambda: report(), pieces=lambda: 1 / 0
    )
    machine = broken.machine()
    assert machine["ready"] is False and "could not run" in machine["missing"][0]
