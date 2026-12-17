"""The pure functions of the live agent, replayed against what they used to answer.

`src/drishti/engine/live/agent.py` is 676 lines of live session, and its five pure
functions are the part that decides things quietly: whether a chunk of audio is voice,
where two frames differ, whether a quote is escaped, what the brain's trailing outcome
group says, and whether a line's result means it did not run. Those are the parts a
rewrite can get subtly wrong while the session tests stay green.

`tests/corpus/live_agent_pure.json` holds 211 cases recorded from the module as it
stood - random PCM across the amplitude range including the exact threshold, frame
pairs with rectangles, size changes and no previous frame, backslash runs before a
quote, parenthesis groups with quoted and escaped parentheses, and outcome strings
including the ones that quote an element name such as `button "Send (ok)"`. This file
replays them; any difference names the case that caught it.
"""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw

from drishti.engine.live import agent

CORPUS = Path(__file__).with_name("corpus") / "live_agent_pure.json"


def load() -> dict:
    return json.loads(CORPUS.read_text(encoding="utf-8"))


def draw(spec: dict) -> Image.Image:
    image = Image.new("RGB", tuple(spec["size"]), tuple(spec["bg"]))
    pen = ImageDraw.Draw(image)
    for rect in spec.get("rects", []):
        pen.rectangle(tuple(rect[:4]), fill=tuple(rect[4]))
    return image


def test_the_corpus_is_the_size_it_says_it_is() -> None:
    data = load()
    assert sum(len(data[k]) for k in ("voiced", "diff_box", "escaped", "trailing_group", "act_failed")) == 211


def test_voice_is_decided_the_way_it_was() -> None:
    wrong = [
        case
        for case in load()["voiced"]
        if agent.voiced(bytes.fromhex(case["hex"]), case.get("threshold", 0.01)) is not case["out"]
    ]
    assert not wrong, f"{len(wrong)} chunks decided differently, first: {wrong[0]}"


def test_the_change_box_is_found_the_way_it_was() -> None:
    wrong = []
    for case in load()["diff_box"]:
        frac, box = agent.diff_box(draw(case["prev"]) if case["prev"] else None, draw(case["cur"]))
        if round(frac, 6) != case["frac"] or (list(box) if box else None) != case["box"]:
            wrong.append((case, round(frac, 6), list(box) if box else None))
    assert not wrong, f"{len(wrong)} pairs measured differently, first: {wrong[0]}"


def test_an_escaped_quote_is_read_the_way_it_was() -> None:
    wrong = [c for c in load()["escaped"] if agent._escaped(c["text"], c["i"]) is not c["out"]]
    assert not wrong, f"first: {wrong[0]}"


def test_the_trailing_group_is_read_the_way_it_was() -> None:
    wrong = [c for c in load()["trailing_group"] if agent._trailing_group(c["text"]) != c["out"]]
    assert not wrong, f"first: {wrong[0]}"


def test_a_failed_line_is_recognised_the_way_it_was() -> None:
    wrong = [c for c in load()["act_failed"] if agent.act_failed(c["status"]) is not c["out"]]
    assert not wrong, f"first: {wrong[0]}"
