"""The live agent's tool plumbing, replayed against what it answered before.

`tests/corpus/live_agent_tools.json` was recorded from the module as it stood by
scripts/record_live_agent_tools.py, over a fake session, backend, resolver and decider.
It holds what `_resolve_line` does with eleven lines (a quoted target, a find ref, a raw
coordinate pair refused, a line that is not a command, a target that is not on screen, a
ref that does not exist, a scroll, a drag, a point, two targets in one line), what each
tool handler returns and what it emits, and what `_tool` records and replies for a known
tool, an unknown one and one with bad arguments.

One behaviour worth knowing is pinned here rather than fixed: a bare `ok` status counts as
a failed line, because `act_failed` only trusts an outcome group the brain wrote or a
literal "(ok)" ending. A real client sends "click 10 20 (ok)", so the corpus uses that.
"""

from __future__ import annotations

import contextlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from drishti.engine.live.agent import LiveAgent, LiveEvent
from drishti.engine.types import Frame

CORPUS = Path(__file__).with_name("corpus") / "live_agent_tools.json"
FRAME = Frame(b"\xff\xd8jpeg", 800, 600, 1.0, seq=1)


class Clock:
    def __init__(self, t: float = 100.0) -> None:
        self.t = t

    def now(self) -> float:
        return self.t


class Ring:
    def __init__(self, frame: Frame | None) -> None:
        self.frame = frame

    def newest(self) -> Frame | None:
        return self.frame

    async def wait_for(self, predicate, timeout: float = 0.0):
        return self.frame if self.frame is not None and predicate(self.frame) else None


class Found:
    def __init__(self, label: str, x: int = 10, y: int = 20, via: str = "ocr") -> None:
        self.label = label
        self.x = x
        self.y = y
        self.via = via


class Resolver:
    def __init__(self, found: dict) -> None:
        self.found = found
        self.stats = {"finds": 0, "misses": 0}
        self.asked: list = []

    async def find(self, target, wait_s: float = 0.6):
        self.asked.append([target, wait_s])
        return self.found.get(target)


class Backend:
    def __init__(self) -> None:
        self.max_fps = 10.0
        self.name = "gemini"
        self.model = "m-1"
        self.replies: list = []
        self.texts: list = []

    async def send_tool_result(self, call_id, name, result) -> None:
        self.replies.append({"call_id": call_id, "name": name, "result": result})

    async def send_text(self, text) -> None:
        self.texts.append(text)


class Decider:
    def __init__(self, probability) -> None:
        self.probability = probability

    async def decide(self, questions, images=None):
        if self.probability is None:
            return []
        return [SimpleNamespace(probability=self.probability)]


class Sess:
    def __init__(self, frame: Frame | None, statuses: tuple) -> None:
        self.clock = Clock()
        self.ring = Ring(frame)
        self.events: list = []
        self.acted: list = []
        self.statuses = list(statuses)
        self.started: list = []
        self.job = None
        self.tasks = SimpleNamespace(recent=lambda n: [], get=lambda i: None)

    async def emit(self, kind, **kwargs) -> None:
        self.events.append({"kind": kind, **kwargs})

    async def emit_media(self, kind, data) -> None:
        self.events.append({"kind": f"media:{kind}", "bytes": len(data)})

    @contextlib.contextmanager
    def live_turn(self):
        yield True

    async def live_act(self, lines):
        self.acted.append(list(lines))
        return [self.statuses.pop(0) if self.statuses else "click 10 20 (ok)" for _ in lines]

    async def start(self, text, user: bool = True):
        self.started.append({"text": text, "user": user})
        return {"task_id": 7}

    def describe(self, task):
        return {"state": "done", "notes": ["finished"]}


FOUND = {"Search": Found("Search"), "a": Found("a", 1, 2), "list": Found("list", 3, 4)}


def agent(frame: Frame | None = FRAME, statuses: tuple = ("click 10 20 (ok)",), probability: float | None = 0.8):
    sess = Sess(frame, statuses)
    backend = Backend()
    resolver = Resolver(dict(FOUND))
    a = LiveAgent(sess, backend, resolver, Decider(probability))
    a.refs["t1"] = Found("known", 100, 200)
    return a, sess, backend, resolver


def load() -> dict:
    return json.loads(CORPUS.read_text(encoding="utf-8"))


def plain(value: object) -> object:
    return json.loads(json.dumps(value, default=str))


def test_the_corpus_is_the_size_it_says_it_is() -> None:
    data = load()
    assert (len(data["resolve_line"]), len(data["tools"]), len(data["tool_dispatch"])) == (11, 12, 3)


@pytest.mark.parametrize("case", load()["resolve_line"], ids=lambda c: c["line"])
def test_every_resolved_line_comes_back_the_same(case: dict) -> None:
    async def run():
        a, sess, backend, resolver = agent()
        return await a._resolve_line(case["line"])

    resolved, err = pytest.importorskip("asyncio").run(run())
    assert [resolved, err] == [case["resolved"], case["error"]]


def test_every_tool_answer_comes_back_the_same() -> None:
    import asyncio

    calls = {
        "say": lambda a: a.tool_say(text="done"),
        "say_long": lambda a: a.tool_say(text="x" * 400),
        "find_hit": lambda a: a.tool_find(target="Search"),
        "find_miss": lambda a: a.tool_find(target="Nothing"),
        "check_yes": lambda a: a.tool_check(question="is it done?"),
        "check_no_frame": lambda a: a.tool_check(question="is it done?"),
        "act_ok": lambda a: a.tool_act(lines=["click @t1"]),
        "act_string": lambda a: a.tool_act(lines='click @t1\n\ntype "hi"'),
        "act_empty": lambda a: a.tool_act(lines=[]),
        "act_fails": lambda a: a.tool_act(lines=["click @t1", 'type "hi"']),
        "draw_ok": lambda a: a.tool_draw(lines=["circle @t1 30"]),
        "draw_bad": lambda a: a.tool_draw(lines=["not a draw"]),
    }
    wrong = []
    for case in load()["tools"]:
        frame = None if case["name"] == "check_no_frame" else FRAME
        statuses = (
            ('click 10 20 (ok)', 'type "hi" (denied: risk 1.00 (not confirmed))')
            if case["name"] == "act_fails"
            else ("click 10 20 (ok)", "click 10 20 (ok)")
        )

        async def run(case=case, frame=frame, statuses=statuses):
            a, sess, backend, resolver = agent(frame=frame, statuses=statuses)
            result = await calls[case["name"]](a)
            return {
                "result": result,
                "events": sess.events,
                "acted": sess.acted,
                "asked": resolver.asked,
                "decisions": a.metrics.decisions,
                "refs": sorted(a.refs),
            }

        got = plain(asyncio.run(run()))
        want = {k: case[k] for k in ("result", "events", "acted", "asked", "decisions", "refs")}
        if got != want:
            wrong.append((case["name"], want, got))
    assert not wrong, wrong[0]


def test_every_tool_call_is_recorded_and_replied_the_same() -> None:
    import asyncio

    calls = [("say", {"text": "hi"}), ("nope", {}), ("act", {"lines": ["bogus"]})]
    for case, (name, args) in zip(load()["tool_dispatch"], calls, strict=True):

        async def run(name=name, args=args):
            a, sess, backend, resolver = agent()
            await a._tool(LiveEvent(kind="tool_call", name=name, args=args, call_id="c1"))
            return {
                "replies": backend.replies,
                "trace": a.trace,
                "calls": a.metrics.tool_calls,
                "errors": a.metrics.errors,
            }

        got = plain(asyncio.run(run()))
        want = {k: case[k] for k in ("replies", "trace", "calls", "errors")}
        assert got == want, case["name"]
