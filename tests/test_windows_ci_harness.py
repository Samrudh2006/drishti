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
