"""The benchmark's six clocks: the product's own six, each named with its reason.

The row this file holds is "named bench clocks". The failure it is built against is a
benchmark that publishes numbers under names nobody agreed on, and a plan that asks for
"six clocks" while the tree has no list to check either side against. So the list is
here, in `benchmark_desktop.CLOCKS`, it is the same six `drishti.clock.CLOCKS` names,
and every one of them publishes - as a number when the run recorded one, and as the
reason it has none when it did not. A clock is never dropped from the report and never
published as a zero.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from drishti.clock import CLOCKS as PRODUCT_CLOCKS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from benchmark_desktop import CLOCKS, NO_SAMPLE, clock_samples, published_clocks  # noqa: E402


def test_the_benchmark_publishes_the_products_own_six_clocks() -> None:
    assert tuple(CLOCKS) == PRODUCT_CLOCKS


def test_every_clock_says_what_its_gap_contains_and_why_it_is_worth_publishing() -> None:
    """Two marks and a meaning, per clock: a name with no span is a word, not a clock."""
    for name, why in CLOCKS.items():
        span, _, meaning = why.partition(": ")
        start, _, end = span.partition(" -> ")
        assert start.strip() and end.strip(), (name, why)
        assert len(meaning.split()) >= 2, (name, why)


def test_every_clock_has_a_reason_for_having_no_sample() -> None:
    assert set(NO_SAMPLE) == set(CLOCKS)


def test_all_six_are_published_when_the_run_records_nothing() -> None:
    published = published_clocks({}, records=0)
    assert tuple(published) == PRODUCT_CLOCKS
    for name, item in published.items():
        assert "unmeasured" in item, (name, item)
        assert "p50_ms" not in item and "n" not in item, f"{name} published a number it did not measure"


def test_a_measured_clock_publishes_its_quantiles_and_the_rest_say_why() -> None:
    published = published_clocks({"transport": [1.0, 2.0, 3.0, 4.0]}, records=4)
    assert published["transport"]["p50_ms"] == 2.0
    assert published["transport"]["p95_ms"] == 4.0
    assert published["transport"]["n"] == 4
    assert "4 recorded command(s)" in published["feedback"]["unmeasured"], published["feedback"]


def test_the_record_reader_takes_the_six_and_skips_the_null_and_the_rest(tmp_path: Path) -> None:
    """A real record: two extra gaps, one null, one line that is not a timing record."""
    record = {
        "type": "timing",
        "clocks": {"observation": 1.5, "transport": None, "inference": 2.0, "line": 9.0, "total": 12.0},
    }
    (tmp_path / "s_one.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"type": "task_start", "task_id": 1}),
                json.dumps(record),
                "{not json",
                "",
            ]
        ),
        encoding="utf-8",
    )
    samples, records = clock_samples(tmp_path)
    assert records == 1
    assert samples == {"observation": [1.5], "inference": [2.0]}, samples


def test_a_gap_the_reader_does_not_publish_is_never_in_the_table() -> None:
    """The negative control: `line` and `total` are marks, not two more clocks."""
    published = published_clocks({"line": [1.0], "total": [2.0], "transport": [3.0]}, records=1)
    assert set(published) == set(PRODUCT_CLOCKS)
    assert "line" not in published and "total" not in published
