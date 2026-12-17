"""The live agent's session class, replayed against what it answered before.

`tests/corpus/live_agent_pure.json` covers the module's pure functions. This covers the
class around them, over a fake session, backend and resolver, so a rewrite of the class
has to keep the same answers: the frame gap it asks for while the user speaks, while a
tool runs, while a call is still going and when none of that is true; the summary it
reports, field by field, including the per-minute rate, the cost and the last five
errors; how much audio the queue takes before it starts dropping; and the ref keys it
hands out in order.

Recorded from the module as it stood, by scripts/record_live_agent_class.py.
"""

from __future__ import annotations

import json
from pathlib import Path

from drishti.engine.live.agent import LiveAgent

CORPUS = Path(__file__).with_name("corpus") / "live_agent_class.json"


class Clock:
    def __init__(self, t: float = 100.0) -> None:
        self.t = t

    def now(self) -> float:
        return self.t


class Sess:
    def __init__(self, t: float = 100.0) -> None:
        self.clock = Clock(t)


class Backend:
    def __init__(self, fps: float = 10.0, name: str = "gemini", model: str = "m-1") -> None:
        self.max_fps = fps
        self.name = name
        self.model = model


class Resolver:
    stats = {"finds": 3, "misses": 1}


class Found:
    def __init__(self, label: str) -> None:
        self.label = label
        self.x = 1
        self.y = 2
        self.via = "ocr"


def agent(fps: float = 10.0, idle_gap: float = 3.0, now: float = 100.0) -> LiveAgent:
    return LiveAgent(Sess(now), Backend(fps), Resolver(), None, idle_gap_s=idle_gap)


def load() -> dict:
    return json.loads(CORPUS.read_text(encoding="utf-8"))


def plain(value: object) -> object:
    """`value` as the corpus stores it: JSON, with anything odd turned into a string."""
    return json.loads(json.dumps(value, default=str))


def test_the_corpus_is_the_size_it_says_it_is() -> None:
    data = load()
    assert (len(data["frame_gap"]), len(data["summary"]), len(data["feed_audio"]), len(data["ref"])) == (10, 2, 1, 3)


def test_every_frame_gap_comes_back_the_same() -> None:
    wrong = []
    for case in load()["frame_gap"]:
        a = agent(fps=case["fps"], idle_gap=case["idle_gap"], now=case["now"])
        a.last_voice_t = case["last_voice_t"]
        a.last_tool_t = case["last_tool_t"]
        for _ in range(case["tasks"]):
            a.tasks.add(object())
        got = a.frame_gap()
        if got != case["gap"]:
            wrong.append((case["name"], case["gap"], got))
    assert not wrong, wrong


def test_every_summary_comes_back_the_same() -> None:
    a = agent(now=160.0)
    cases = load()["summary"]
    if plain(a.summary()) != cases[0]["summary"]:
        raise AssertionError(f"fresh: want {cases[0]['summary']} got {plain(a.summary())}")

    b = agent(now=160.0)
    b.metrics.started_t = 100.0
    b.metrics.frames_sent = 12
    b.metrics.crops_sent = 3
    b.metrics.audio_s = 4.5
    b.metrics.tool_calls = [{"t": 1.0}, {"t": 2.0}]
    b.metrics.decisions = 2
    b.metrics.interrupts = 1
    b.metrics.errors = [f"e{i}" for i in range(8)]
    if plain(b.summary()) != cases[1]["summary"]:
        raise AssertionError(f"used: want {cases[1]['summary']} got {plain(b.summary())}")


def test_the_audio_queue_drops_what_it_cannot_hold() -> None:
    case = load()["feed_audio"][0]
    a = agent()
    for _ in range(case["puts"]):
        a.feed_audio(b"\x00\x00" * 4)
    assert (a.audio_q.qsize(), a.audio_q.maxsize) == (case["queued"], case["maxsize"])


def test_refs_are_handed_out_in_order() -> None:
    a = agent()
    got = [{"label": f"f{i}", "key": a._ref(Found(f"f{i}"))} for i in range(3)]
    assert got == load()["ref"]
