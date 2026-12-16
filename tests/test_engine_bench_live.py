"""What the live bench measures and how it reports it, pinned before the port.

The bench is what tells us whether the live loop is fast enough and what it costs.
Its arithmetic is pure: the voiced span of a WAV, the decision cost estimate, the
median and nearest-rank p95 the table quotes, the per-mode and per-client summary,
and the markdown table a person reads. Those are pinned here; the bench's own
session plumbing needs a live model and a client and is not.

The module is named once, so pointing BENCH at our module runs the same tests.
"""

from __future__ import annotations

import importlib
import math
import os
import struct
import wave
from pathlib import Path
from typing import Any

import pytest

BENCH = os.environ.get("DRISHTI_BENCH_LIVE_MODULE", "vendored.bench_live")


def mod() -> Any:
    return importlib.import_module(BENCH)


def result(**kw: Any) -> Any:
    base = dict(mode="live", run=1, client="headless")
    base.update(kw)
    return mod().RunResult(**base)


def wav(path: Path, samples: list[int], rate: int = 24_000, width: int = 2, channels: int = 1) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(b"".join(int(s).to_bytes(2, "little", signed=True) for s in samples))
    return path


# ------------------------------------------------------------------- the constants


def test_the_bench_says_what_it_asks_for_and_what_it_expects() -> None:
    bench = mod()
    assert bench.WIRE_RATE == 24_000
    assert bench.CHUNK_S == 0.04
    assert bench.CLIENTS == ("headless", "overlay")
    assert "Search for Jev" in bench.REQUEST_TEXT
    assert "[[slnc 800]]" in bench.REQUEST, "the spoken request spells out the pause"


def test_the_wire_header_is_a_byte_a_double_and_an_int() -> None:
    """The client and the bench agree on this framing; a change here breaks both."""
    header = mod().HEADER
    assert header.size == struct.calcsize(">BdI") == 13


# ----------------------------------------------------------------------- the audio


def test_a_wav_is_read_at_the_wire_rate(tmp_path: Path) -> None:
    bench = mod()
    path = wav(tmp_path / "a.wav", [0] * 4800, rate=24_000)
    pcm, rate = bench.read_wav(path)
    assert rate == 24_000
    assert len(pcm) == 4800 * 2


def test_a_wav_at_another_rate_is_resampled_to_the_wire_rate(tmp_path: Path) -> None:
    bench = mod()
    path = wav(tmp_path / "b.wav", [0] * 4800, rate=48_000)
    pcm, rate = bench.read_wav(path)
    assert rate == 24_000
    assert len(pcm) // 2 == 2400, "half the samples, because the file was at twice the rate"


def test_a_wav_that_is_not_16_bit_mono_is_refused(tmp_path: Path) -> None:
    bench = mod()
    stereo = wav(tmp_path / "c.wav", [0] * 4800, channels=2)
    with pytest.raises(ValueError):
        bench.read_wav(stereo)


def test_the_voiced_span_skips_leading_and_trailing_quiet() -> None:
    bench = mod()
    quiet, loud = 0, 8000
    samples = [quiet] * 2400 + [loud] * 4800 + [quiet] * 2400  # 100 ms quiet, 200 ms speech, 100 ms quiet
    first, end = bench.voiced_span(b"".join(s.to_bytes(2, "little", signed=True) for s in samples), 24_000)
    assert first == 0.1
    assert abs(end - 0.3) < 0.02


def test_a_recording_with_no_speech_is_all_span() -> None:
    bench = mod()
    first, end = bench.voiced_span(b"\x00\x00" * 2400, 24_000)
    assert (first, end) == (0.0, 0.1), "nothing voiced: the whole file is the span, not an error"


# ------------------------------------------------------------------- the accounting


def test_a_decision_costs_a_dime_per_million_input_tokens() -> None:
    bench = mod()
    assert bench.decision_cost({"calls": 0, "images": 0}) == 0.0
    one_call = bench.decision_cost({"calls": 1, "images": 0})
    assert one_call == 300 * 0.10 / 1e6
    with_image = bench.decision_cost({"calls": 1, "images": 1})
    assert with_image == (300 + 1600) * 0.10 / 1e6


def test_a_counting_decider_counts_calls_and_images_and_keeps_the_name() -> None:
    import asyncio

    bench = mod()

    class Inner:
        name = "fake"

        async def decide(self, questions: list[Any], **kw: Any) -> list[str]:
            return ["answer"]

    counter = {"calls": 0, "images": 0}
    wrapped = bench.CountingDecider(Inner(), counter)
    assert wrapped.name == "fake"
    out = asyncio.run(wrapped.decide([], images=[1, 2]))
    assert out == ["answer"]
    assert counter == {"calls": 1, "images": 2}


# ---------------------------------------------------------------- the statistics


def test_the_median_ignores_missing_values() -> None:
    bench = mod()
    assert bench.median([1, 2, 3, None]) == 2
    assert bench.median([None, None]) is None
    assert bench.median([]) is None


def test_p95_is_nearest_rank_and_is_the_slowest_under_twenty_runs() -> None:
    bench = mod()
    assert bench.p95(list(range(1, 11))) == 10
    assert bench.p95(list(range(1, 41))) == 38, "ceil(0.95 * 40) is 38, one-based"
    assert bench.p95([5]) == 5
    assert bench.p95([]) is None


def test_a_spread_says_median_p95_and_how_many_runs_have_it() -> None:
    bench = mod()
    assert bench.spread([10, 20, 30]) == "20 / 30 (3)"
    assert bench.spread([10, None]) == "10 / 10 (1)"
    assert bench.spread([None]) == "-"


def test_a_success_rate_is_a_fraction_and_a_percentage() -> None:
    bench = mod()
    assert bench.success_rate([result(ok=True), result(ok=True), result(ok=False)]) == "2/3 (67%)"
    assert bench.success_rate([]) == "-"


def test_a_number_is_formatted_to_the_decimals_asked_for() -> None:
    bench = mod()
    assert bench._fmt(None) == "-"
    assert bench._fmt(3.7) == "4"
    assert bench._fmt(3.14159, 2) == "3.14"
    assert bench._fmt(3.0, 4) == "3.0000"


# -------------------------------------------------------------------- the summary


def test_the_summary_groups_by_mode_and_client() -> None:
    bench = mod()
    rows = bench.summary(
        [
            result(run=1, ok=True, end_to_first_ms=100),
            result(run=2, ok=False, end_to_first_ms=300),
            result(run=3, client="overlay", ok=True, end_to_first_ms=200),
        ]
    )
    assert [row["mode"] for row in rows] == ["live", "live"]
    live = rows[0]
    assert (live["client"], live["runs"], live["verified"]) == ("headless", 2, 1)
    assert live["success_rate"] == 0.5
    assert live["failed_runs"] == [2]
    assert live["end_to_first_ms"] == {"n": 2, "median": 200, "p95": 300}


def test_the_summary_counts_only_the_runs_that_have_each_latency() -> None:
    bench = mod()
    rows = bench.summary([result(run=1, frame_to_decided_ms=50), result(run=2)])
    assert rows[0]["frame_to_decided_ms"] == {"n": 1, "median": 50, "p95": 50}
    assert rows[0]["end_to_verified_ms"] == {"n": 0, "median": None, "p95": None}


def test_the_columns_put_live_first_then_the_overlay_variants() -> None:
    bench = mod()
    columns = bench._columns(
        [
            result(mode="dry", run=1),
            result(mode="live", run=2, client="overlay"),
            result(mode="live", run=3),
            result(mode="live", run=4, client="overlay"),
        ]
    )
    assert columns == ["live", "live (overlay)", "dry"]


# --------------------------------------------------------------------- the table


def test_the_table_is_markdown_with_a_column_per_mode() -> None:
    bench = mod()
    text = bench.table([result(run=1, ok=True, end_to_first_ms=120, cost_usd=0.0042)])
    lines = text.splitlines()
    assert lines[0].startswith("| Over runs (median unless stated) | live |")
    assert lines[1].startswith("|---|")
    assert "| Runs verified (success rate) | 1/1 (100%) |" in text
    assert "Speech end -> first action (ms), median / p95 (n)" in text
    assert "Cost per run (USD, paid-tier prices)" in text


def test_a_failed_run_is_listed_with_its_note() -> None:
    bench = mod()
    text = bench.table([result(run=7, ok=False, notes=["the second result never opened"])])
    assert "Failed runs" in text
    assert "live run 7: the second result never opened" in text


def test_a_run_with_no_note_says_it_was_not_verified() -> None:
    text = mod().table([result(run=8, ok=False)])
    assert "live run 8: not verified" in text


# ---------------------------------------------------------- where the time went


def test_the_first_action_marks_become_the_gaps_between_them() -> None:
    bench = mod()
    r = result()
    bench.first_marks(
        r, [{"frame_t": 1.0, "decided_t": 1.25, "posted_t": 1.3, "acked_t": 1.5}]
    )
    assert (r.first_frame, r.first_decided, r.first_posted, r.first_acked) == (1.0, 1.25, 1.3, 1.5)
    assert (r.frame_to_decided_ms, r.decided_to_posted_ms, r.posted_to_acked_ms) == (250, 50, 200)


def test_a_missing_mark_leaves_its_gap_empty_rather_than_zero() -> None:
    bench = mod()
    r = result()
    bench.first_marks(r, [{"frame_t": 1.0, "decided_t": None, "posted_t": 1.3}])
    assert r.frame_to_decided_ms is None
    assert r.decided_to_posted_ms is None
    assert r.posted_to_acked_ms is None


def test_no_marks_leaves_the_result_alone() -> None:
    bench = mod()
    r = result()
    bench.first_marks(r, [])
    assert r.first_frame is None and r.frame_to_decided_ms is None


def test_the_nearest_rank_p95_of_a_single_run_is_that_run() -> None:
    bench = mod()
    assert bench.p95([42.0]) == 42.0
    assert math.isclose(bench.p95([1.0, 2.0]), 2.0)
