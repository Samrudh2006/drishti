"""Dexter's pure answers, replayed against what they gave before the rewrite.

`src/drishti/engine/point/dexter.py` is a network client with a small, sharp core around
it: what a server URL may be (and never echoing it, because it can carry a key), which
host counts as this machine, whether frames would cross the network in clear, where a
lit pixel region is, the request pacing ported from Dexter's step player, the pointer's
summary line, and the cursor position in pixels.

tests/corpus/dexter_pure.json was recorded from the module as it stood, by
scripts/record_dexter_pure.py: 16 URLs (with userinfo, query, fragment, wrong path, wrong
scheme, no scheme, IPv6), 9 hosts, 5 cleartext checks, 4 lit-region images, two pacing
traces including the press-twice path, 4 summaries and 2 cursor positions.
"""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from drishti.engine.point import dexter
from drishti.engine.point.wire import Actions, Rect

CORPUS = Path(__file__).with_name("corpus") / "dexter_pure.json"


def plain(value: object) -> object:
    """`value` as the corpus stores it: JSON, so tuples are lists."""
    return json.loads(json.dumps(value, default=str))


def load() -> dict:
    return json.loads(CORPUS.read_text(encoding="utf-8"))


def actions(rows, first=10, read=10) -> Actions:
    return Actions(
        session_id="s",
        rows=tuple(rows),
        first_frame_id=first,
        read_frame_id=read,
        inference_ms=1.0,
        step_status=None,
    )


def test_the_corpus_is_the_size_it_says_it_is() -> None:
    data = load()
    assert [len(data[k]) for k in ("check_url", "is_loopback", "cleartext_remote", "lit_bbox", "steps", "summary")] == [
        16,
        9,
        5,
        4,
        2,
        4,
    ]


def test_every_url_answer_comes_back_the_same() -> None:
    for case in load()["check_url"]:
        try:
            got = {"url": case["url"], "ok": dexter.check_url(case["url"])}
        except dexter.PointerError as exc:
            got = {"url": case["url"], "error": str(exc)}
        assert got == case, case["url"]


def test_every_host_and_cleartext_answer_comes_back_the_same() -> None:
    for case in load()["is_loopback"]:
        assert {"host": case["host"], "loopback": dexter.is_loopback(case["host"])} == case
    for case in load()["cleartext_remote"]:
        assert {"url": case["url"], "cleartext": dexter.cleartext_remote(case["url"])} == case


def test_every_lit_region_comes_back_the_same() -> None:
    pixels = {
        "black": [(0, 0, 0)] * 4,
        "white": [(255, 255, 255)] * 4,
        "dot": [(0, 0, 0), (0, 0, 0), (255, 255, 255), (0, 0, 0)],
        "dim": [(20, 20, 20)] * 4,
    }
    for case in load()["lit_bbox"]:
        img = Image.new("RGB", (2, 2))
        img.putdata(pixels[case["name"]])
        assert plain({"name": case["name"], "bbox": dexter.lit_bbox(img)}) == case


def test_the_pacing_comes_back_the_same() -> None:
    trace = []
    steps = dexter._Steps(stride=4)
    for frame in (0, 1, 4, 8):
        trace.append({"frame": frame, "due": steps.due(frame)})
    steps.requested(8)
    trace.append(
        {"frame": 8, "after_request": True, "due_8": steps.due(8), "due_11": steps.due(11), "due_12": steps.due(12)}
    )
    steps.take(actions([(0.0, 0.0, 0.0, 0.0, 0.0)] * 2), 12)
    trace.append(
        {
            "after_take": True,
            "due_12": steps.due(12),
            "due_13": steps.due(13),
            "due_14": steps.due(14),
            "request_after": steps.request_after,
            "steps_end": steps.steps_end,
            "rows": [list(row) for row in steps.rows],
        }
    )

    steps2 = dexter._Steps(stride=4)
    steps2.take(actions([(1.0, 1.0, 1.0, 1.0, 1.0)] * 2, first=12, read=10), 0)
    second = [
        {
            "after_take": True,
            "request_after": steps2.request_after,
            "steps_end": steps2.steps_end,
            "due_0": steps2.due(0),
            "due_1": steps2.due(1),
            "due_2": steps2.due(2),
        }
    ]
    assert plain([trace, second]) == load()["steps"]


def test_every_summary_comes_back_the_same() -> None:
    for case in load()["summary"]:
        assert {"kwargs": case["kwargs"], "summary": dexter.PointResult(**case["kwargs"]).summary()} == case


def test_every_cursor_position_comes_back_the_same() -> None:
    for case in load()["cursor_px"]:
        rect = Rect(*case["rect"])
        assert plain({"state": case["state"], "rect": case["rect"], "px": list(dexter._cursor_px(tuple(case["state"]), rect))}) == case
