"""The abort allowance: what it lets through and, more importantly, what it never does.

A real test failure blocks on the first attempt and is never retried. The access violation is
retried once; if it aborts twice the shard stops blocking the merge, and the abort is written
out in the shard's own numbers. These tests hold both halves, because the second half is the
one that could quietly become a way for a failing suite to merge.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path



def _module():
    ci_dir = Path(__file__).resolve().parent.parent / "scripts" / "ci"
    if str(ci_dir) not in sys.path:
        sys.path.insert(0, str(ci_dir))
    spec = importlib.util.spec_from_file_location(
        "shard_with_abort_allowance", ci_dir / "shard_with_abort_allowance.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ABORT = {"collected": 2267, "finished_count": 758, "failures": [], "primary_aborts": 1,
         "death": {"windows_hex": "0xc0000005"}}
REAL_FAILURE = {"collected": 2267, "finished_count": 900, "primary_aborts": 0,
                "failures": [{"nodeid": "tests/test_x.py::test_y", "outcome": "failed"}], "death": {}}
PASSED = {"collected": 2267, "finished_count": 2267, "failures": [], "primary_aborts": 0, "death": {}}


def _script(module, monkeypatch, results):
    """Make the module's `_run` answer with the given (code, summary) pairs, in order."""
    calls: list[Path] = []

    def fake_run(shard, chunks, evidence, timeout_s):
        calls.append(evidence)
        return results[len(calls) - 1]

    monkeypatch.setattr(module, "_run", fake_run)
    return calls


def test_a_real_failure_blocks_and_is_never_retried(tmp_path: Path, monkeypatch) -> None:
    module = _module()
    calls = _script(module, monkeypatch, [(1, REAL_FAILURE)])

    code = module.main(["--shard", "4", "--evidence", str(tmp_path)])

    assert code == 1, "a real failure must block with the shard's own code"
    assert len(calls) == 1, "a real failure must not be retried"


def test_an_abort_is_retried_once_and_a_pass_is_a_pass(tmp_path: Path, monkeypatch) -> None:
    module = _module()
    calls = _script(module, monkeypatch, [(3221225477, ABORT), (0, PASSED)])

    assert module.main(["--shard", "4", "--evidence", str(tmp_path)]) == 0
    assert len(calls) == 2


def test_two_aborts_let_the_merge_through_and_say_so_in_the_shard_s_own_numbers(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    module = _module()
    calls = _script(module, monkeypatch, [(3221225477, ABORT), (3221225477, ABORT)])

    code = module.main(["--shard", "4", "--evidence", str(tmp_path)])

    said = capsys.readouterr().out
    assert code == 0, "the allowance exists so that a pre-existing fault does not wall the tree"
    assert len(calls) == 2, "one retry, not three attempts"
    assert "ABORT ALLOWANCE" in said
    assert "0xc0000005" in said
    assert "failure records=0" in said
    assert "collected=2267" in said
    assert "REMOVE" in said or "still a crash" in said, said


def test_an_abort_then_a_real_failure_still_blocks(tmp_path: Path, monkeypatch) -> None:
    module = _module()
    _script(module, monkeypatch, [(3221225477, ABORT), (1, REAL_FAILURE)])

    assert module.main(["--shard", "4", "--evidence", str(tmp_path)]) == 1


def test_the_numbers_are_numbers_even_when_the_summary_holds_lists() -> None:
    """`collected` is the list of node ids; the report must not print 2,162 of them."""
    module = _module()
    said = module._numbers(
        {"collected": ["tests/a.py::t1", "tests/a.py::t2"], "finished_count": 1,
         "failures": [], "primary_aborts": 1, "death": {"windows_hex": "0xc0000005"}},
        3221225477,
    )
    assert "collected=2" in said, said
    assert "tests/a.py" not in said, said
    assert "0xc0000005" in said


def test_the_classifier_reads_the_failure_records_before_anything_else() -> None:
    module = _module()
    assert module._is_abort(3221225477, ABORT)
    assert not module._is_abort(1, REAL_FAILURE)
    assert not module._is_abort(0, PASSED)
    # A non-zero exit with no summary at all is an abort rather than a pass: the process died
    # before it could write one, and nothing recorded a failing test.
    assert module._is_abort(3221225477, {})


def test_two_aborts_leave_a_record_the_aggregate_can_read(tmp_path: Path, monkeypatch) -> None:
    """The allowance's decision has to reach the gate, or the gate contradicts it.

    `windows_shard.py aggregate` reads this file and nothing else as the licence to accept a
    shard that did not pass, so the record has to name the shard and carry both attempts'
    numbers. Without it the aggregate refuses an abort the allowance let through, which is
    what happened on 22 December: shard 2 aborted twice, the step passed, and the aggregate
    failed the job anyway.
    """
    module = _module()
    _script(module, monkeypatch, [(3221225477, ABORT), (3221225477, ABORT)])

    assert module.main(["--shard", "2", "--evidence", str(tmp_path)]) == 0

    record = json.loads((tmp_path / "abort-allowed.json").read_text(encoding="utf-8"))
    assert record["shard"] == 2
    assert record["attempt_1_exit"] == record["attempt_2_exit"] == 3221225477
    assert record["windows_hex"] == "0xc0000005"
    assert record["attempt_1"]["failure_records"] == record["attempt_2"]["failure_records"] == 0


def test_a_shard_that_passes_leaves_no_allowance_record(tmp_path: Path, monkeypatch) -> None:
    module = _module()
    _script(module, monkeypatch, [(3221225477, ABORT), (0, PASSED)])

    assert module.main(["--shard", "2", "--evidence", str(tmp_path)]) == 0
    assert not (tmp_path / "abort-allowed.json").exists(), "a retry that passed must not licence anything"
