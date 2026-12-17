"""What the session clock and the per-action timings say, pinned before they move.

`clock` is the one piece every other part of the engine times itself against, and
`_win32` is the two-line Windows helper the input and capture paths share. Both
are small, and both are still vendored while the modules that use them are ours.

The modules are named once, so the same tests run after they move.
"""

from __future__ import annotations

import importlib
import os
import sys
import time
from typing import Any

import pytest

CLOCK = os.environ.get("DRISHTI_CLOCK_MODULE", "drishti.clock")
WIN32 = os.environ.get("DRISHTI_WIN32_MODULE", "drishti._win32")


def mod() -> Any:
    return importlib.import_module(CLOCK)


def win() -> Any:
    return importlib.import_module(WIN32)


# ------------------------------------------------------------------ the clock


def test_the_clock_counts_seconds_since_it_was_made() -> None:
    clock = mod().SessionClock()
    first = clock.now()
    assert 0.0 <= first < 1.0, "a new clock starts near zero"
    time.sleep(0.02)
    assert clock.now() > first


def test_the_clock_only_moves_forward_and_never_goes_back() -> None:
    clock = mod().SessionClock()
    readings = [clock.now() for _ in range(50)]
    assert readings == sorted(readings)


def test_a_monotonic_reading_maps_into_session_time() -> None:
    clock = mod().SessionClock()
    later = clock.t0_mono + 12.5
    # Adding 12.5 to the monotonic reading and taking it back off is not exact in
    # binary floating point; the clock is a difference of two readings, so it is
    # compared as one. On a machine up for about 254 s this came back as
    # 12.500000000000028.
    assert clock.from_mono(later) == pytest.approx(12.5, abs=1e-9)
    assert clock.from_mono(clock.t0_mono) == 0.0


def test_a_session_time_maps_back_to_wall_clock() -> None:
    clock = mod().SessionClock()
    assert abs(clock.wall(0.0) - clock.t0_wall) < 1e-6
    assert abs(clock.wall(5.0) - (clock.t0_wall + 5.0)) < 1e-6


def test_a_gap_in_milliseconds_is_rounded_to_one_decimal() -> None:
    ms = mod().ms
    assert ms(1.0, 1.5) == 500.0
    assert ms(0.0, 0.01234) == 12.3
    assert ms(2.0, 1.0) == -1000.0, "a negative gap is reported, not clamped"


def test_a_gap_with_a_missing_end_is_missing() -> None:
    ms = mod().ms
    assert ms(None, 1.0) is None
    assert ms(1.0, None) is None
    assert ms(None, None) is None


def test_the_six_clocks_are_named_in_order() -> None:
    assert mod().CLOCKS == ("observation", "transport", "inference", "dispatch", "app_response", "feedback")


# ------------------------------------------------------------- the action timing


def timing(**kw: Any) -> Any:
    base = dict(turn=1, index=0, command="click 10 10")
    base.update(kw)
    return mod().ActionTiming(**base)


def test_every_clock_is_the_gap_between_its_two_marks() -> None:
    c = timing(
        frame_t=1.0,
        request_t=1.2,
        headers_t=1.5,
        line_start_t=1.8,
        line_done_t=2.0,
        dispatched_t=2.1,
        app_response_t=2.6,
        feedback_t=3.0,
    ).clocks()
    assert c["observation"] == 200.0
    assert c["transport"] == 300.0
    assert c["inference"] == 300.0
    assert c["dispatch"] == 100.0
    assert c["app_response"] == 500.0
    assert c["feedback"] == 400.0
    assert c["line"] == 200.0
    assert c["total"] == 1100.0


def test_a_missing_headers_mark_falls_back_to_the_request() -> None:
    c = timing(request_t=1.0, headers_t=None, line_start_t=1.4).clocks()
    assert c["transport"] is None
    assert c["inference"] == 400.0, "inference starts where the request was sent"


def test_a_timing_with_no_marks_has_no_clocks() -> None:
    c = timing().clocks()
    assert set(c) == {"observation", "transport", "inference", "dispatch", "app_response", "feedback", "line", "total"}
    assert all(v is None for v in c.values())


def test_the_formatted_line_names_each_clock_and_says_ms() -> None:
    text = timing(frame_t=1.0, request_t=1.2, dispatched_t=2.0).format()
    assert text.endswith(" ms")
    assert "obs=200" in text
    assert "total=1000" in text


def test_a_missing_clock_is_a_dash_rather_than_a_zero() -> None:
    text = timing().format()
    assert "obs=-" in text
    assert "total=-" in text
    assert "0" not in text.replace("ms", "")


def test_a_timing_becomes_a_dict_with_its_clocks_inside() -> None:
    d = timing(frame_t=1.0, dispatched_t=1.5).to_dict()
    assert d["turn"] == 1 and d["index"] == 0 and d["command"] == "click 10 10"
    assert d["clocks"]["total"] == 500.0
    assert "extra" in d


def test_extra_marks_are_kept_and_are_not_shared_between_timings() -> None:
    a = timing()
    b = timing()
    a.extra["note"] = "first"
    assert b.extra == {}, "the dict is per timing, not a class attribute"


# ------------------------------------------------------------------ the win32 tag


def test_our_injected_events_carry_a_tag_of_their_own() -> None:
    assert win().OUR_TAG == 0x05C7D1FE


def test_asking_for_dpi_awareness_off_windows_does_nothing() -> None:
    """The helper is called from shared code; off Windows it must return quietly."""
    if sys.platform == "win32":
        pytest_skip("this asserts the non-Windows path")
    win().ensure_dpi_aware()
    win().ensure_dpi_aware()


def pytest_skip(reason: str) -> None:
    import pytest

    pytest.skip(reason)
