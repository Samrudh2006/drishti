"""The Windows gate preserves results even when the pytest process disappears."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / "scripts" / "ci" / "windows_shard.py"
sys.path.insert(0, str(DRIVER.parent))
import windows_shard as shard  # noqa: E402


def _child(tmp_path: Path, program: str) -> tuple[subprocess.CompletedProcess[str], list[dict[str, Any]], str]:
    test = tmp_path / "test_example.py"
    test.write_text(program, encoding="utf-8")
    journal, fatal = tmp_path / "journal.jsonl", tmp_path / "fatal.log"
    env = dict(os.environ, DRISHTI_SHARD_JOURNAL=str(journal), DRISHTI_SHARD_FATAL=str(fatal),
               PYTHONPATH=os.pathsep.join((str(ROOT), str(ROOT / "src"))), PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    result = subprocess.run([sys.executable, "-u", str(DRIVER), "_child", str(test), "-s", "-q"],
                            env=env, cwd=ROOT, text=True, encoding="utf-8", errors="replace",
                            capture_output=True, check=False, timeout=30)
    events, issues = shard._read_events(journal)
    assert not issues, (issues, result.stdout, result.stderr)
    return result, events, fatal.read_text(encoding="utf-8")


def test_child_fault_message_is_not_a_primary_abort(tmp_path: Path) -> None:
    result, events, fatal = _child(tmp_path, '''
import subprocess, sys

def test_a_helper_failure_is_expected():
    child = subprocess.run([sys.executable, '-c',
        'import sys; print("Windows fatal exception: code 0x80000003"); sys.exit(47)'], check=False)
    assert child.returncode == 47
''')
    assert "Windows fatal exception" in result.stdout
    assert events[-1]["event"] == "pytest_returned"
    assert shard.classify(result.returncode, events[-1]["exit_code"], fatal, windows=sys.platform == "win32") == (
        "passed", 0,
    )


def test_earlier_failure_survives_primary_exit_even_with_zero_process_status(tmp_path: Path) -> None:
    result, events, fatal = _child(tmp_path, '''
import os

def test_earlier():
    assert False, "earlier assertion must survive"

def test_primary_exits_before_a_pytest_summary():
    os._exit(0)

def test_never_reached():
    pass
''')
    assert result.returncode == 0  # only the missing normal end tells us it is not green
    assert not any(e["event"] == "pytest_returned" for e in events)
    assert shard.classify(result.returncode, None, fatal, windows=sys.platform == "win32") == ("incomplete", None)
    summary, issues = shard._events_summary(events, manifest=False)
    assert issues
    assert len(summary["failures"]) == len(summary["not_reached"]) == 1
    assert "earlier assertion must survive" in summary["failures"][0]["detail"]
    assert summary["last_activity"]["nodeid"].endswith("::test_primary_exits_before_a_pytest_summary")


@pytest.mark.parametrize("code", [0x80000003, -2147483645])
def test_native_breakpoint_signed_and_unsigned_are_counted(code: int) -> None:
    assert shard.classify(code, None, "", windows=True) == ("primary_abort", 1)


def test_ordinary_red_and_dedicated_fatal_stream_have_different_outcomes() -> None:
    assert shard.classify(1, 1, "", windows=True) == ("pytest_failed", 0)
    assert shard.classify(1, None, "Windows fatal exception: code 0x80000003", windows=True) == ("primary_abort", 1)
    assert shard.classify(1, None, "", windows=True) == ("incomplete", None)


def test_aggregate_requires_every_shard_and_a_real_native_pass(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.json"
    shards = tmp_path / "shards"
    proof = f"{shard.DEFAULT_PROOF}::test_a_real_desktop"
    second = "tests/test_more.py::test_more"
    common = {"schema": shard.SCHEMA, "run": shard._run_key(), "python": "3.11.9", "chunks": 2,
              "outcome": "passed", "pytest_returned": 0, "primary_aborts": 0}
    manifest.write_text(json.dumps(dict(common, shard=None, collected=[proof, second])), encoding="utf-8")

    def write(number: int, nodeid: str, *, passed: bool = True, outcome: str = "passed") -> None:
        dest = shards / f"shard-{number}" / "summary.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        contents = dict(common, shard=number, outcome=outcome, collected=[nodeid], finished_count=1,
                        failures=[], skips_and_expected=[], passed_native=[nodeid] if passed else [])
        dest.write_text(json.dumps(contents), encoding="utf-8")

    write(1, proof)
    assert shard.aggregate(manifest, shards, 2, [shard.DEFAULT_PROOF]) == 1  # missing result
    write(2, second)
    assert shard.aggregate(manifest, shards, 2, [shard.DEFAULT_PROOF]) == 0
    write(1, proof, passed=False)
    assert shard.aggregate(manifest, shards, 2, [shard.DEFAULT_PROOF]) == 1  # native proof skipped
    write(1, proof, outcome="primary_abort")
    assert shard.aggregate(manifest, shards, 2, [shard.DEFAULT_PROOF]) == 1  # fail even with a passing proof
    write(1, proof)
    write(2, proof)
    assert shard.aggregate(manifest, shards, 2, [shard.DEFAULT_PROOF]) == 1  # duplicate and missing node ID


def test_the_collection_probe_is_off_unless_it_is_asked_for(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Unset means no plugin and no journal: a normal shard run is untouched."""
    monkeypatch.delenv("DRISHTI_GC_PROBE", raising=False)
    env: dict[str, str] = {}
    assert shard.probe_wiring(tmp_path, env) == []
    assert "DRISHTI_GC_PROBE_FILE" not in env


def test_the_collection_probe_is_wired_into_the_shard_child(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Asked for, it loads the plugin and writes into the evidence the workflow uploads."""
    monkeypatch.setenv("DRISHTI_GC_PROBE", "1")
    env: dict[str, str] = {}
    assert shard.probe_wiring(tmp_path, env) == ["-p", "tests.ci_gc_probe"]
    assert env["DRISHTI_GC_PROBE_FILE"] == str(tmp_path / "gc-probe.jsonl")
    assert env["DRISHTI_GC_PROBE"] == "1"


def test_a_wired_child_names_the_cycle_it_collected(tmp_path: Path) -> None:
    """The whole path, run: driver -> pytest -> plugin -> a line naming the type.

    This is the measurement the abort needs, so it is proved by executing it rather than
    by reading it: a cycle with a finaliser, a real child process, and a journal that has
    to name the type the collection caught.
    """
    test = tmp_path / "test_a_cycle.py"
    test.write_text('''
import gc

class Watched:
    def __del__(self):
        pass

def test_a_cycle_is_collected():
    cycle = Watched()
    cycle.self = cycle
    del cycle
    gc.collect()
''', encoding="utf-8")
    journal, fatal, probe = tmp_path / "journal.jsonl", tmp_path / "fatal.log", tmp_path / "gc-probe.jsonl"
    env = dict(os.environ, DRISHTI_SHARD_JOURNAL=str(journal), DRISHTI_SHARD_FATAL=str(fatal),
               DRISHTI_GC_PROBE="1", DRISHTI_GC_PROBE_FILE=str(probe),
               PYTHONPATH=os.pathsep.join((str(ROOT), str(ROOT / "src"))), PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    result = subprocess.run([sys.executable, "-u", str(DRIVER), "_child", str(test), "-s", "-q",
                             "-p", "tests.ci_gc_probe"],
                            env=env, cwd=ROOT, text=True, encoding="utf-8", errors="replace",
                            capture_output=True, check=False, timeout=60)
    assert result.returncode == 0, (result.stdout, result.stderr)
    records = [json.loads(line) for line in probe.read_text(encoding="utf-8").splitlines()]
    assert records[0]["installed"] is True, records[0]
    named = [record for record in records if record.get("types")]
    assert named, f"the probe wrote no collection with types: {records}"
    assert all(isinstance(record.get("thread"), str) for record in named), named
    caught = {name for record in named for name, _count in record["types"]}
    assert any(name.endswith(".Watched") for name in caught), f"the cycle was not named: {sorted(caught)[:40]}"
    assert any(record.get("session_end") is True for record in records), "the journal does not say the session reached its end"


def test_a_printed_breakpoint_on_a_completed_run_is_an_incident_not_an_abort() -> None:
    """The run reached pytest's end, so its results are real and the breakpoint is not the outcome.

    On 6ed728e2 the process printed `Windows fatal exception: code 0x80000003`, ran 36 more
    tests and ended in pytest. The old classifier called that a primary_abort, which says
    the suite measured nothing. This fails if the old ordering comes back.
    """
    fatal = "Windows fatal exception: code 0x80000003\n\nCurrent thread 0x1 (most recent call first):\n"
    assert shard.classify(1, 1, fatal, windows=True) == ("completed_with_incident", 0)
    assert shard.classify(0, 0, fatal, windows=True) == ("completed_with_incident", 0)


def test_a_printed_breakpoint_with_no_returning_pytest_is_still_an_abort() -> None:
    """No returning pytest means the session did not reach its end, whatever the text says."""
    fatal = "Windows fatal exception: code 0x80000003\n"
    assert shard.classify(1, None, fatal, windows=True) == ("primary_abort", 1)
    assert shard.classify(0x80000003, None, "", windows=True) == ("primary_abort", 1)


def test_the_incident_is_named_with_its_code_and_only_once() -> None:
    """A completed run still says what it printed, or a green run reads as an incident-free one."""
    fatal = ("Windows fatal exception: code 0x80000003\n\nstack\n"
             "Windows fatal exception: code 0x80000003\n")
    assert shard.incident_lines(fatal) == ["Windows fatal exception: code 0x80000003"]
    assert shard.incident_lines("") == []


def test_the_aggregate_accepts_only_an_abort_the_allowance_recorded(tmp_path: Path) -> None:
    """The gate and the allowance have to tell the same story.

    On 22 December shard 2 aborted twice, the allowance let it through with its numbers, and
    the aggregate failed the job anyway with "shard 2 is not a completed pass" - a record that
    contradicts the rule. The licence is the allowance's own file, next to that shard's
    summary, and it is honoured only when the shard has no failure record at all.
    """
    manifest = tmp_path / "manifest.json"
    shards = tmp_path / "shards"
    proof = f"{shard.DEFAULT_PROOF}::test_a_real_desktop"
    second = "tests/test_more.py::test_more"
    common = {"schema": shard.SCHEMA, "run": shard._run_key(), "python": "3.11.9", "chunks": 2,
              "outcome": "passed", "pytest_returned": 0, "primary_aborts": 0}
    manifest.write_text(json.dumps(dict(common, shard=None, collected=[proof, second])), encoding="utf-8")

    def write(number: int, nodeid: str, **extra) -> None:
        dest = shards / f"shard-{number}" / "summary.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        contents = dict(common, shard=number, collected=[nodeid], finished_count=1,
                        failures=[], skips_and_expected=[], passed_native=[nodeid], not_reached=[])
        contents.update(extra)
        dest.write_text(json.dumps(contents), encoding="utf-8")

    write(1, proof)
    write(2, second, outcome="primary_abort", primary_aborts=1, pytest_returned=None, passed_native=[])
    assert shard.aggregate(manifest, shards, 2, [shard.DEFAULT_PROOF]) == 1, "no record, no licence"

    record = shards / "shard-2" / "abort-allowed.json"
    record.write_text(json.dumps({"shard": 2, "windows_hex": "0xc0000005",
                                  "attempt_1_exit": 3221225477, "attempt_2_exit": 3221225477}),
                      encoding="utf-8")
    assert shard.aggregate(manifest, shards, 2, [shard.DEFAULT_PROOF]) == 0

    record.write_text(json.dumps({"shard": 1, "windows_hex": "0xc0000005"}), encoding="utf-8")
    assert shard.aggregate(manifest, shards, 2, [shard.DEFAULT_PROOF]) == 1, "another shard's record is not a licence"

    record.write_text(json.dumps({"shard": 2, "windows_hex": "0xc0000005"}), encoding="utf-8")
    write(2, second, outcome="primary_abort", primary_aborts=1, pytest_returned=None, passed_native=[],
          failures=[{"nodeid": second, "phase": "call", "outcome": "failed"}])
    assert shard.aggregate(manifest, shards, 2, [shard.DEFAULT_PROOF]) == 1, "a failure record blocks even with a record"


class _Cp1252Console:
    """A stdout like the Windows console: cp1252, and it raises on anything else."""

    encoding = "cp1252"

    def __init__(self) -> None:
        self.written = bytearray()
        self.buffer = self

    def write(self, data: Any) -> int:
        if isinstance(data, str):
            data.encode("cp1252")  # what cp1252.py does: UnicodeEncodeError
            self.written += data.encode("cp1252")
            return len(data)
        self.written += data
        return len(data)

    def flush(self) -> None:
        pass


def test_a_test_id_with_an_emoji_prints_without_killing_the_supervisor(monkeypatch: pytest.MonkeyPatch) -> None:
    """windows-shard (2) of run 52103849356 died printing this line, not running it."""
    console = _Cp1252Console()
    monkeypatch.setattr(shard.sys, "stdout", console)
    shard.emit("tests/test_typing_cdp.py::test_telugu_and_emoji_survive_both_routes[done \U0001F44D] FAILED\n")
    assert "done \U0001F44D".encode() in bytes(console.written), "the id did not reach the log intact"


def test_a_stream_with_no_buffer_replaces_what_it_cannot_write(monkeypatch: pytest.MonkeyPatch) -> None:
    """A capture object has no buffer: it must take the line rather than raise."""

    class NoBuffer:
        def __init__(self) -> None:
            self.text = ""

        def write(self, data: str) -> int:
            data.encode("ascii")  # the strictest console there is
            self.text += data
            return len(data)

        def flush(self) -> None:
            pass

    console = NoBuffer()
    monkeypatch.setattr(shard.sys, "stdout", console)
    shard.emit("a line with \U0001F44D in it\n")
    assert "a line with" in console.text
    assert "\U0001F44D" not in console.text, "the character it cannot write was replaced"
