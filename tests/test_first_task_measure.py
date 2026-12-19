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


def test_only_the_requested_task_done_counts() -> None:
    def state(title: str, status: str) -> dict[str, Any]:
        return {"task": {"tasks": [{"title": title, "state": status}]}}

    instruction = measure_mod.INSTRUCTION
    assert not measure_mod.task_done(state(instruction, "active"))
    assert not measure_mod.task_done(state(instruction, "planned"))
    assert not measure_mod.task_done(state("open Calculator", "done"))
    assert measure_mod.task_done({"state": state(instruction, "done")})
    assert not measure_mod.task_done({})


def test_waiting_returns_the_seconds_it_took() -> None:
    clock = {"now": 0.0}
    answers = [{"phase": "running"}, {"phase": "running"}, {"phase": "done"}]

    def ask() -> dict[str, Any]:
        return answers.pop(0)

    state, took = measure_mod.wait_until(
        ask,
        lambda s: s.get("phase") == "done",
        deadline_s=100.0,
        every_s=1.0,
        clock=lambda: clock["now"],
        sleep=lambda seconds: clock.__setitem__("now", clock["now"] + seconds),
    )
    assert state["phase"] == "done"
    assert took == 2.0, took


def test_a_phase_that_never_finished_is_none_and_not_a_number() -> None:
    clock = {"now": 0.0}

    def ask() -> dict[str, Any]:
        return {"phase": "running"}

    _, took = measure_mod.wait_until(
        ask,
        lambda s: s.get("phase") == "done",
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


def test_a_run_without_a_page_records_the_reason_but_no_success_times(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    exe = tmp_path / "drishti-client.exe"
    exe.write_bytes(b"MZ")

    def refused(*args: Any) -> Any:
        raise RuntimeError("the client exited 1 before setup answered")

    monkeypatch.setattr(measure_mod, "start_page", refused)
    record = measure_mod.measure(tmp_path, measure_mod.INSTRUCTION, exe=exe)
    assert "exited 1" in record["error"]
    assert not record["complete"] and all(value is None for value in record["phases"].values())


@pytest.fixture
def fresh_runner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, dict[str, Any]]:
    exe = tmp_path / "drishti-client.exe"
    exe.write_bytes(b"MZ")
    tag = "qwen3-vl:2b"
    offer = f"ollama:{tag}"
    monkeypatch.setenv("DRISHTI_MODEL_TAG", tag)
    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    monkeypatch.setenv("DRISHTI_LOCAL_LLM", "preexisting-value")
    monkeypatch.delenv("DRISHTI_INSTALL_SECONDS", raising=False)
    script: dict[str, Any] = {"calls": [], "reported": "done", "verify": True}
    script["before"] = {774}
    instruction = measure_mod.INSTRUCTION

    class Client:
        returncode = 0

        def poll(self) -> int:
            return 0

        def wait(self, timeout: int) -> None:
            script["calls"].append("wait")

    def start(executable: Path, log: Path, env: dict[str, str], timeout: float) -> tuple[Client, str]:
        assert executable == exe
        assert "OPENAI_API_KEY" not in env and "DRISHTI_LOCAL_LLM" not in env
        script["calls"].append(log.name)
        script.setdefault("profile", env["DRISHTI_HOME"])
        assert script["profile"] == env["DRISHTI_HOME"]
        return Client(), log.stem

    def get(url: str) -> dict[str, Any]:
        assert url == ("client" if script.get("auto") else "client-after-model")
        if "api/say" not in script["calls"]:
            return {"model": {"ready": True, "kind": "local", "source": offer}, "mode": "drive"}
        if "api/consent" not in script["calls"]:
            return {"consent": {"needed": True, "consent_id": "this-run"}}
        return {"task": {"status": "available", "tasks": [{"title": instruction, "state": script["reported"]}]}}

    def post(url: str, endpoint: str, body: dict[str, Any]) -> dict[str, Any]:
        script["calls"].append(endpoint)
        if endpoint == "api/check":
            if script.get("auto"):
                return {"state": {"model": {"ready": True, "kind": "local", "source": offer}, "mode": "drive"}}
            return {"state": {"model": {"ready": False, "offer": offer}}}
        if endpoint == "api/use-local":
            assert body == {"spec": offer}
            return {"saved": True}
        if endpoint == "api/say":
            assert url == ("client" if script.get("auto") else "client-after-model")
            assert body == {"text": instruction}
        if endpoint == "api/consent":
            assert body == {"approved": True}
            return {"answered": True}
        return {"accepted": True}

    def read_notepad(before: set[int]) -> bool:
        assert before == script["before"]
        script["calls"].append("read-notepad")
        return bool(script["verify"])

    monkeypatch.setattr(measure_mod, "start_page", start)
    monkeypatch.setattr(measure_mod, "post", post)
    monkeypatch.setattr(measure_mod, "get", get)
    monkeypatch.setattr(measure_mod, "grab", lambda path: path.write_bytes(b"png"))
    monkeypatch.setattr(measure_mod, "working_set_mb", lambda pid: 200.0 if pid else None)
    monkeypatch.setattr(measure_mod, "pids", lambda: {"drishti-client.exe": "1234", "drishti.exe": "1235"})
    monkeypatch.setattr(measure_mod.time, "sleep", lambda s: None)
    monkeypatch.setattr(measure_mod, "notepad_pids", lambda: script["before"])
    monkeypatch.setattr(measure_mod, "notepad_has_hello", read_notepad)
    return exe, script


def test_model_is_saved_then_reopened_before_the_task_and_read_back(
    tmp_path: Path,
    fresh_runner: tuple[Path, dict[str, Any]],
) -> None:
    exe, script = fresh_runner
    record = measure_mod.measure(tmp_path, measure_mod.INSTRUCTION, exe=exe, install_s=41.0)
    assert "error" not in record, record.get("error")
    assert script["calls"] == [
        "client.log",
        "api/check",
        "api/use-local",
        "api/quit",
        "wait",
        "client-after-model.log",
        "api/say",
        "api/consent",
        "read-notepad",
    ]
    assert set(record["phases"]) == {
        "launch_to_page_s",
        "model_setup_s",
        "first_task_s",
        "launch_to_first_task_s",
        "install_to_first_task_s",
    }
    assert len(record["screenshots"]) == 3
    assert record["ram_mb"]["after_page"] == 200.0
    assert record["complete"] is True and record["notepad_verified"] is True
    assert record["phases"]["install_to_first_task_s"] == round(41.0 + record["phases"]["launch_to_first_task_s"], 1)
    assert json.loads(json.dumps(record))["where"] == "windows-latest runner"


def test_an_already_ready_model_neither_writes_config_nor_restarts(
    tmp_path: Path,
    fresh_runner: tuple[Path, dict[str, Any]],
) -> None:
    exe, script = fresh_runner
    script["auto"] = True
    record = measure_mod.measure(tmp_path, measure_mod.INSTRUCTION, exe=exe, install_s=41.0)
    assert record["complete"] and record["notepad_verified"]
    assert record["model_setup"] == "auto_detected"
    assert script["calls"] == ["client.log", "api/check", "api/say", "api/consent", "read-notepad"]


@pytest.mark.parametrize("reported,verify", [("done", False), ("planned", True), ("failed", True)])
def test_no_durations_without_action_and_independent_readback(
    tmp_path: Path,
    fresh_runner: tuple[Path, dict[str, Any]],
    reported: str,
    verify: bool,
) -> None:
    exe, script = fresh_runner
    script.update(reported=reported, verify=verify)
    record = measure_mod.measure(tmp_path, measure_mod.INSTRUCTION, exe=exe, install_s=41.0)
    assert record["error"] and not record["complete"]
    assert record["phases"]["first_task_s"] is None
    assert record["phases"]["install_to_first_task_s"] is None
    assert record["phases"]["launch_to_first_task_s"] is None
    if reported != "done":
        assert "read-notepad" not in script["calls"]


def test_without_the_install_time_only_the_launch_to_task_time_is_available(
    tmp_path: Path,
    fresh_runner: tuple[Path, dict[str, Any]],
) -> None:
    exe, _ = fresh_runner
    record = measure_mod.measure(tmp_path, measure_mod.INSTRUCTION, exe=exe)
    assert record["complete"] and record["install_s"] is None
    assert record["phases"]["install_to_first_task_s"] is None
    assert record["phases"]["launch_to_first_task_s"] is not None
    assert "not handed over" in record["install_from"]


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
