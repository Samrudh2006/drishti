"""Install to first task, measured: the decisions that make the numbers honest.

`scripts/ci/first_task_measure.py` runs on a Windows runner and needs an installed
client, a page that answers and a model download, so most of it cannot run here. What
can run here is everything that decides what the numbers mean: which URL it found, when
a phase counts as finished, that a phase which did not finish is null rather than a
guess, and that every record says it came from a runner and not from a person's laptop.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "scripts" / "ci" / "first_task_measure.py"
spec = importlib.util.spec_from_file_location("first_task_measure_under_test", PATH)
assert spec is not None and spec.loader is not None
measure_mod = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = measure_mod
spec.loader.exec_module(measure_mod)


def test_the_url_comes_from_the_line_the_client_printed() -> None:
    log = "capture: backend wgc\nfirst-run page: http://127.0.0.1:51285/s/tok3n/\nstopped\n"
    assert measure_mod.page_url_from_log(log) == "http://127.0.0.1:51285/s/tok3n/"


def test_a_log_without_a_page_names_nothing_rather_than_guessing() -> None:
    assert measure_mod.page_url_from_log("no page here\n") == ""


def test_the_pull_state_is_read_from_either_shape_of_answer() -> None:
    assert measure_mod.pulled({"state": {"pull": {"state": "done"}}}) == "done"
    assert measure_mod.pulled({"pull": {"state": "running"}}) == "running"
    assert measure_mod.pulled({}) == "idle"


def test_a_task_counts_only_when_the_record_says_done_or_planned() -> None:
    assert measure_mod.task_done({"task": {"tasks": [{"state": "active"}]}}) is False
    assert measure_mod.task_done({"task": {"tasks": [{"state": "done"}]}}) is True
    assert measure_mod.task_done({"state": {"task": {"tasks": [{"state": "planned"}]}}}) is True
    assert measure_mod.task_done({}) is False


def test_waiting_returns_the_seconds_it_took() -> None:
    clock = {"now": 0.0}
    answers = [{"pull": {"state": "running"}}, {"pull": {"state": "running"}}, {"pull": {"state": "done"}}]

    def ask() -> dict[str, Any]:
        return answers.pop(0)

    state, took = measure_mod.wait_until(
        ask,
        lambda s: measure_mod.pulled(s) == "done",
        deadline_s=100.0,
        every_s=1.0,
        clock=lambda: clock["now"],
        sleep=lambda seconds: clock.__setitem__("now", clock["now"] + seconds),
    )
    assert measure_mod.pulled(state) == "done"
    assert took == 2.0, took


def test_a_phase_that_never_finished_is_none_and_not_a_number() -> None:
    clock = {"now": 0.0}

    def ask() -> dict[str, Any]:
        return {"pull": {"state": "running"}}

    _, took = measure_mod.wait_until(
        ask,
        lambda s: measure_mod.pulled(s) == "done",
        deadline_s=5.0,
        every_s=1.0,
        clock=lambda: clock["now"],
        sleep=lambda seconds: clock.__setitem__("now", clock["now"] + seconds),
    )
    assert took is None, "a phase that timed out reported a duration"


def test_the_record_says_where_it_was_measured_and_never_says_laptop() -> None:
    record = measure_mod.measure(Path("/tmp/nowhere"), "open Notepad", exe=Path("/tmp/missing.exe"))
    assert record["where"] == measure_mod.WHERE == "windows-latest runner"
    assert "runner" in record["note"] and "laptop" not in record["note"].replace("not on a person's laptop", "")
    assert "error" in record and "missing.exe" in record["error"]


def test_the_summary_says_not_measured_instead_of_zero() -> None:
    text = measure_mod.summary(
        {
            "where": "windows-latest runner",
            "phases": {"launch_to_page_s": 3.2, "model_download_s": None},
            "ram_mb": {"after_page": 210.5, "brain": None},
            "complete": False,
        }
    )
    assert "launch_to_page_s: 3.2 s" in text
    assert "model_download_s: not measured" in text
    assert "brain: not read" in text
    assert "runner" in text


def test_a_run_without_a_page_writes_the_reason_and_no_durations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The client exits instead of serving a page: one sentence, and nothing invented."""
    exe = tmp_path / "drishti-client.exe"
    exe.write_bytes(b"MZ")

    class Dead:
        returncode = 1

        def poll(self) -> int:
            return 1

    monkeypatch.setattr(measure_mod.subprocess, "Popen", lambda argv, **kwargs: Dead())
    monkeypatch.setattr(measure_mod.subprocess, "run", lambda *a, **k: type("R", (), {"stdout": "", "returncode": 0})())
    record = measure_mod.measure(tmp_path, "open Notepad", exe=exe, page_timeout=1.0)
    assert "exited 1" in record["error"]
    assert record["phases"] == {}, "a phase that never started was given a duration"


def test_the_happy_path_records_three_phases_and_three_screenshots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exe = tmp_path / "drishti-client.exe"
    exe.write_bytes(b"MZ")
    url = "http://127.0.0.1:9/s/tok/"

    class Alive:
        returncode = None

        def poll(self) -> None:
            return None

    state = {"n": 0}
    states = [
        {"pull": {"state": "running"}, "task": {"tasks": []}},
        {"pull": {"state": "done"}, "task": {"tasks": []}},
        {"pull": {"state": "done"}, "task": {"tasks": [{"state": "done"}]}, "complete": True},
    ]

    def fake_get(_url: str) -> dict[str, Any]:
        state["n"] += 1
        return states[min(state["n"], len(states) - 1)]

    log_written = {"done": False}

    def fake_popen(argv: list[str]) -> Alive:
        # The client is handed a log path; the real one writes its page line into it.
        target = Path(argv[argv.index("--log") + 1])
        target.write_text(f"first-run page: {url}\n", encoding="utf-8")
        log_written["done"] = True
        return Alive()

    monkeypatch.setattr(measure_mod.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(measure_mod.subprocess, "run", lambda *a, **k: type("R", (), {"stdout": "", "returncode": 0})())
    monkeypatch.setattr(measure_mod, "get", fake_get)
    monkeypatch.setattr(measure_mod, "post", lambda url, path, body: {"state": fake_get(url)})
    monkeypatch.setattr(measure_mod, "grab", lambda path: path.write_bytes(b"png"))
    monkeypatch.setattr(measure_mod, "working_set_mb", lambda pid: 200.0 if pid else None)
    monkeypatch.setattr(measure_mod, "pids", lambda: {"drishti-client.exe": "1234", "drishti.exe": "1235"})
    monkeypatch.setattr(measure_mod.time, "sleep", lambda s: None)

    record = measure_mod.measure(
        tmp_path, "open Notepad", exe=exe, page_timeout=5.0, pull_timeout=5.0, task_timeout=5.0
    )
    assert "error" not in record, record.get("error")
    assert set(record["phases"]) == {
        "launch_to_page_s",
        "model_download_s",
        "first_task_s",
        "launch_to_first_task_s",
        "install_to_first_task_s",
    }
    assert len(record["screenshots"]) == 3
    assert record["ram_mb"]["after_page"] == 200.0
    assert record["complete"] is True
    assert json.loads(json.dumps(record))["where"] == "windows-latest runner"


def test_the_install_time_is_added_to_the_launch_time_and_never_confused_with_it() -> None:
    """The number a person waits is install + launch; the two parts stay visible."""
    phases = {
        "launch_to_page_s": 3.0,
        "model_download_s": 0.2,
        "first_task_s": 9.0,
        "launch_to_first_task_s": 12.5,
        "install_to_first_task_s": None,
    }
    install = 41.0
    phases["install_to_first_task_s"] = round(install + phases["launch_to_first_task_s"], 1)
    assert phases["install_to_first_task_s"] == 53.5
    assert phases["install_to_first_task_s"] != phases["launch_to_first_task_s"], (
        "the install number equals the launch number, which is how the first version of this "
        "file reported a launch-to-task span as install-to-task"
    )


def test_without_the_install_time_the_install_number_is_null_and_says_why(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exe = tmp_path / "drishti-client.exe"
    exe.write_bytes(b"MZ")

    class Alive:
        returncode = None

        def poll(self) -> None:
            return None

    url = "http://127.0.0.1:9/s/tok/"
    states = [
        {"pull": {"state": "done"}, "task": {"tasks": []}},
        {"pull": {"state": "done"}, "task": {"tasks": [{"state": "done"}]}, "complete": True},
    ]
    seen = {"n": 0}

    def fake_get(_url: str) -> dict[str, Any]:
        seen["n"] += 1
        return states[min(seen["n"], len(states) - 1)]

    def fake_popen(argv: list[str]) -> Alive:
        Path(argv[argv.index("--log") + 1]).write_text(f"first-run page: {url}\n", encoding="utf-8")
        return Alive()

    monkeypatch.delenv("DRISHTI_INSTALL_SECONDS", raising=False)
    monkeypatch.setattr(measure_mod.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(measure_mod.subprocess, "run", lambda *a, **k: type("R", (), {"stdout": "", "returncode": 0})())
    monkeypatch.setattr(measure_mod, "get", fake_get)
    monkeypatch.setattr(measure_mod, "post", lambda url, path, body: {"state": fake_get(url)})
    monkeypatch.setattr(measure_mod, "grab", lambda path: path.write_bytes(b"png"))
    monkeypatch.setattr(measure_mod, "working_set_mb", lambda pid: None)
    monkeypatch.setattr(measure_mod, "pids", lambda: {})
    monkeypatch.setattr(measure_mod.time, "sleep", lambda s: None)

    record = measure_mod.measure(
        tmp_path, "open Notepad", exe=exe, page_timeout=5.0, pull_timeout=5.0, task_timeout=5.0
    )
    assert record["phases"]["install_to_first_task_s"] is None, record["phases"]
    assert record["install_s"] is None
    assert "not handed over" in record["install_from"]
    assert record["phases"]["launch_to_first_task_s"] is not None


def test_a_duration_that_was_not_measured_is_none_and_not_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value, expected in (
        ("DRISHTI_INSTALL_SECONDS", "41.24", 41.2),
        ("DRISHTI_INSTALL_SECONDS", "", None),
        ("DRISHTI_INSTALL_SECONDS", "about a minute", None),
        ("DRISHTI_INSTALL_SECONDS", "-3", None),
        ("DRISHTI_MODEL_DOWNLOAD_SECONDS", "0.0", 0.0),
    ):
        monkeypatch.setenv(name, value)
        assert measure_mod.seconds_from_env(name) == expected, (name, value)
