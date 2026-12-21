"""The death record carries the last UI Automation calls, in the file a person reads.

The shard process died with 0xc0000005 inside `GetChildren` (shard 4, head 81c19a50), and
`death.json` did not say so: the breadcrumb was added to the record in memory by the caller,
after the file had already been written, so the artifact carried the crash code and the
machine's event logs and none of the one line that names the call. A merge-blocking report
that shows that file would have wasted the only person who reads it.

These tests hold the file, not the dict: what matters is what is on disk when the run ends.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest


def _shard_module():
    # The shard imports its sibling `split_suite` by plain name, the way it runs in CI.
    ci_dir = str(Path(__file__).resolve().parent.parent / "scripts" / "ci")
    if ci_dir not in sys.path:
        sys.path.insert(0, ci_dir)
    path = Path(ci_dir) / "windows_shard.py"
    spec = importlib.util.spec_from_file_location("windows_shard_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_breadcrumb_tail_is_in_the_record_that_is_written(tmp_path: Path) -> None:
    module = _shard_module()
    lines = [f"{1797885600 + i}.{i:03d} pid=6696 GetChildren PaneControl" for i in range(30)]
    (tmp_path / "uia-breadcrumb.log").write_text("\n".join(lines) + "\n", encoding="utf-8")

    said = module.death_record(tmp_path, 3221225477)

    assert said["windows_hex"] == "0xc0000005"
    assert said["uia_calls_logged"] == 30
    assert len(said["uia_last_calls"]) == 20
    assert said["uia_last_calls"][-1] == lines[-1], "the last call before the fault is not last here"


@pytest.mark.skipif(sys.platform != "win32", reason="the record is written to disk on Windows, where the shard runs")
def test_the_record_on_disk_names_the_call(tmp_path: Path) -> None:
    module = _shard_module()
    (tmp_path / "uia-breadcrumb.log").write_text(
        "1.000 pid=1 GetChildren ButtonControl\n2.000 pid=1 GetChildren ButtonControl\n",
        encoding="utf-8",
    )

    module.death_record(tmp_path, 3221225477)

    written = json.loads((tmp_path / "death.json").read_text(encoding="utf-8"))
    assert written["uia_last_calls"], "death.json does not name the call the process died in"


def test_a_run_with_no_breadcrumb_says_so_rather_than_omitting_the_field(tmp_path: Path) -> None:
    """An absent field reads as "nothing to report"; an empty list reads as "nothing was logged"."""
    module = _shard_module()
    said = module.death_record(tmp_path, 3221225477)
    assert said["uia_last_calls"] == []
    assert said["uia_calls_logged"] == 0


def test_the_record_says_which_process_the_walk_was_in(tmp_path: Path) -> None:
    """A shared breadcrumb makes "the walk died" and "the shard died" look identical.

    Shard 4 at 81c19a50 died with 0xc0000005 while its journal's last event was a passing
    teardown, and every breadcrumb line carried a pid that never appeared in that journal.
    Whether the fault was in the shard or in the element helper is the whole question, and
    one number in the record answers it.
    """
    module = _shard_module()
    (tmp_path / "uia-breadcrumb.log").write_text(
        "1.000 pid=6696 GetChildren PaneControl\n"
        "2.000 pid=6696 GetChildren ButtonControl\n"
        "3.000 pid=7001 GetChildren ButtonControl\n",
        encoding="utf-8",
    )

    said = module.death_record(tmp_path, 3221225477)

    assert said["pid"] == os.getpid()
    assert said["uia_breadcrumb_pids"] == [6696, 7001], said["uia_breadcrumb_pids"]
    assert 6696 not in [said["pid"]], "the record's own pid must be its own"
