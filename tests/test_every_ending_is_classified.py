"""Every ending the loop can name has a status, and the person reads the true one.

The loop names its ending with a string, and `STATUS` in the bridge turns that string
into the status the wire, the pill and the history carry. A string that is not in the
table falls through to "error", so a run that acted and honestly could not see its
effect reached the person as "Task failed" with no next action at all. That is what
happened to `done with an unverified screen` and `done with unverified text`: both were
added to the loop and neither to the table, and the searching lane found it in a run
(50682691441) rather than here.

The literals are read out of the source instead of being listed in this file, because a
list here is a second copy that goes stale the moment a new ending is added - and the
ending added in a hurry is exactly the one nobody classified.
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

from drishti.endings import STATUS_FIXES
from drishti.engine.adapter import STATUS
from drishti.server.session import failure_message

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "drishti"

# `run.stopped = "..."` is how every ending in the loop is named. Only the literal form
# is read: an ending built from a variable is not a string this table can be checked
# against, and no ending is built that way today.
ENDING = re.compile(r'run\.stopped = "([^"]+)"')


def endings_in_the_source() -> set[str]:
    found: set[str] = set()
    for path in sorted(SRC.rglob("*.py")):
        found.update(ENDING.findall(path.read_text(encoding="utf-8")))
    return found


def test_the_scan_finds_the_endings_at_all() -> None:
    """A scan that found nothing would pass every assertion below by being empty."""
    found = endings_in_the_source()
    assert len(found) >= 15, sorted(found)
    assert "done with an unverified screen" in found


def test_every_ending_the_loop_can_name_has_a_status() -> None:
    missing = sorted(ending for ending in endings_in_the_source() if ending not in STATUS)
    assert not missing, f"these endings fall through to 'error': {missing}"


def test_an_unverified_ending_is_not_read_as_a_failure() -> None:
    """What the person sees, not only what the table says.

    The sentence matters more than the status: "Task failed" tells someone their
    instruction did not work, and the next-action line that follows it here says the
    build does not know what to do next. An unverified run acted and nothing watched
    it, which is neither of those.
    """
    result = SimpleNamespace(
        status=STATUS["done with an unverified screen"],
        error="the screen does not show it yet, so I did not mark it done",
        summary="",
        turns=1,
        failed_model="",
        refusals=[],
    )
    text = failure_message(result)
    assert not text.startswith("Task failed"), text
    assert text.startswith("Task ended without verification"), text
    assert text.endswith(STATUS_FIXES["unverified"]), text
