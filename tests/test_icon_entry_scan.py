"""The icon check's window scan has a deadline, and says so when it needs one.

Run 50326392874 printed one line at 15:30:16 and then nothing for ten minutes until the
job killed the step. The scan it was in is `EnumWindows`, which blocks under the win32k
lock when a window on the desktop is not pumping, and no deadline in the script could
interrupt it. So the scan runs on its own thread now and the check reports a scan that did
not come back as a sentence with the duration in it.

These run anywhere: the deadline is a thread join, not a Windows call.
"""

from __future__ import annotations

import importlib.util
import threading
import time
from pathlib import Path
from types import ModuleType


def icon_check() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "icon_entry_check", Path(__file__).resolve().parents[1] / "scripts" / "ci" / "icon_entry_check.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_scan_that_never_returns_gives_up_at_the_deadline() -> None:
    """The scan that hangs, and the thread it leaves behind.

    The work waits on an event this test sets at the end rather than sleeping for thirty
    seconds: the deadline is what the test measures, and a thirty-second sleep left a
    `window-scan` thread running at pytest exit, which the suite's thread audit counted
    against this test. The scan is still abandoned inside `scan_within` - that is the
    behaviour under test - and the event only lets it finish afterwards.
    """
    module = icon_check()
    released = threading.Event()

    def work() -> list[int]:
        released.wait(30.0)
        return []

    started = time.monotonic()
    answer = module.scan_within(0.3, work)
    took = time.monotonic() - started
    assert answer is None, "a scan that never came back was reported as an answer"
    assert 0.25 <= took < 5.0, f"the deadline was 0.3s and the scan took {took:.2f}s"
    released.set()
    for thread in threading.enumerate():
        if thread.name == "window-scan":
            thread.join(2.0)


def test_a_scan_that_returns_is_the_answer() -> None:
    module = icon_check()
    assert module.scan_within(5.0, lambda: [(7, "DrishtiPillWindow-1")]) == [(7, "DrishtiPillWindow-1")]


def test_the_failure_sentence_carries_the_duration() -> None:
    module = icon_check()
    sentence = module.scan_failed(8.0)
    assert "8 s" in sentence, sentence
    assert "did not return" in sentence, sentence
    assert sentence.startswith("FAIL:"), "a check that gives up must say FAIL, not note: " + sentence


def test_the_check_gives_up_with_a_sentence_that_names_the_phase() -> None:
    """The later phases are bounded one by one, and the whole check is bounded too.

    A PowerShell start or a screen grab that never returns is the same hazard the scan
    was, one phase later: the step's ten-minute limit kills it and prints nothing about
    where. The clock over the whole check names the phase it died in.
    """
    module = icon_check()
    gave_up: list[int] = []
    started = time.monotonic()
    module.watch_the_clock(0.3, lambda: "waiting for what the press opened", gave_up.append)
    for _ in range(200):
        if gave_up:
            break
        time.sleep(0.02)
    took = time.monotonic() - started
    assert gave_up == [1], "the clock did not end the check"
    assert took < 5.0, f"the clock took {took:.2f}s to fire on a 0.3s budget"


def test_the_overrun_sentence_carries_the_budget_and_the_phase() -> None:
    module = icon_check()
    sentence = module.overrun_sentence(240.0, "pressing the icon")
    assert sentence.startswith("FAIL:"), sentence
    assert "240 s" in sentence, sentence
    assert "pressing the icon" in sentence, sentence
