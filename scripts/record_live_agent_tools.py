"""Record the live agent's tool plumbing before its rewrite."""

import asyncio
import contextlib
import json
import pathlib
import sys
from types import SimpleNamespace

sys.path.insert(0, "src")

from drishti.engine.live.agent import LiveAgent, LiveEvent
from drishti.engine.types import Frame


class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def now(self):
        return self.t


class Ring:
    def __init__(self, frame=None):
        self.frame = frame

    def newest(self):
        return self.frame

    async def wait_for(self, predicate, timeout=0.0):
        return self.frame if self.frame is not None and predicate(self.frame) else None


class Found:
    def __init__(self, label, x=10, y=20, via="ocr"):
        self.label = label
        self.x = x
        self.y = y
        self.via = via


class Resolver:
    def __init__(self, found=None, stats=None):
        self.found = found or {}
        self.stats = stats or {"finds": 0, "misses": 0}
        self.asked = []

    async def find(self, target, wait_s=0.6):
        self.asked.append((target, wait_s))
        return self.found.get(target)


class Backend:
    def __init__(self):
        self.max_fps = 10.0
        self.name = "gemini"
        self.model = "m-1"
        self.replies = []
        self.texts = []

    async def send_tool_result(self, call_id, name, result):
        self.replies.append({"call_id": call_id, "name": name, "result": result})

    async def send_text(self, text):
        self.texts.append(text)


class Decider:
    def __init__(self, probability):
        self.probability = probability
        self.asked = []

    async def decide(self, questions, images=None):
        self.asked.append({"questions": [q.instructions for q in questions], "images": len(images or [])})
        if self.probability is None:
            return []
        return [SimpleNamespace(probability=self.probability)]


class Sess:
    def __init__(self, frame=None, statuses=("click 10 20 (ok)",)):
        self.clock = Clock(100.0)
        self.ring = Ring(frame)
        self.events = []
        self.acted = []
        self.statuses = list(statuses)
        self.started = []
        self.job = None
        self.tasks = SimpleNamespace(recent=lambda n: [], get=lambda i: None)

    async def emit(self, kind, **kwargs):
        self.events.append({"kind": kind, **kwargs})

    async def emit_media(self, kind, data):
        self.events.append({"kind": f"media:{kind}", "bytes": len(data)})

    @contextlib.contextmanager
    def live_turn(self):
        yield True

    async def live_act(self, lines):
        self.acted.append(list(lines))
        return [self.statuses.pop(0) if self.statuses else "click 10 20 (ok)" for _ in lines]

    async def start(self, text, user=True):
        self.started.append({"text": text, "user": user})
        return {"task_id": 7}

    def describe(self, task):
        return {"state": "done", "notes": ["finished"]}


FRAME = Frame(b"\xff\xd8jpeg", 800, 600, 1.0, seq=1)


def agent(found=None, frame=FRAME, statuses=("click 10 20 (ok)",), probability=0.8):
    sess = Sess(frame=frame, statuses=statuses)
    backend = Backend()
    resolver = Resolver(found)
    decider = Decider(probability)
    a = LiveAgent(sess, backend, resolver, decider)
    return a, sess, backend, resolver, decider


async def run() -> dict:
    cases = {"resolve_line": [], "tools": [], "tool_dispatch": []}

    lines = [
        'click @"Search"',
        "click @t1",
        'type "hello"',
        "click 10 20",
        "not a command at all",
        'click @"Missing"',
        "click @t9",
        'scroll @"list" 0 5',
        'drag @"a" @"b"',
        'point @"a"',
        'click @"Search" @"Second"',
    ]
    for line in lines:
        a, sess, backend, resolver, decider = agent(found={"Search": Found("Search"), "a": Found("a", 1, 2), "list": Found("list", 3, 4)})
        # give the ref table an entry for @t1
        a.refs["t1"] = Found("known", 100, 200)
        resolved, err = await a._resolve_line(line)
        cases["resolve_line"].append({"line": line, "resolved": resolved, "error": err, "refs": sorted(a.refs)})

    for name, call in [
        ("say", lambda a: a.tool_say(text="done")),
        ("say_long", lambda a: a.tool_say(text="x" * 400)),
        ("find_hit", lambda a: a.tool_find(target="Search")),
        ("find_miss", lambda a: a.tool_find(target="Nothing")),
        ("check_yes", lambda a: a.tool_check(question="is it done?")),
        ("check_no_frame", lambda a: a.tool_check(question="is it done?")),
        ("act_ok", lambda a: a.tool_act(lines=['click @t1'])),
        ("act_string", lambda a: a.tool_act(lines="click @t1\n\ntype \"hi\"")),
        ("act_empty", lambda a: a.tool_act(lines=[])),
        ("act_fails", lambda a: a.tool_act(lines=["click @t1", 'type "hi"'])),
        ("draw_ok", lambda a: a.tool_draw(lines=["circle @t1 30"])),
        ("draw_bad", lambda a: a.tool_draw(lines=["not a draw"])),
    ]:
        found = {"Search": Found("Search"), "a": Found("a"), "list": Found("list")}
        frame = None if name == "check_no_frame" else FRAME
        statuses = ("click 10 20 (ok)", 'type "hi" (denied: risk 1.00 (not confirmed))') if name == "act_fails" else ("click 10 20 (ok)", "click 10 20 (ok)")
        a, sess, backend, resolver, decider = agent(found=found, frame=frame, statuses=statuses)
        a.refs["t1"] = Found("known", 100, 200)
        result = await call(a)
        cases["tools"].append(
            {
                "name": name,
                "result": result,
                "events": sess.events,
                "acted": sess.acted,
                "asked": resolver.asked,
                "decisions": a.metrics.decisions,
                "refs": sorted(a.refs),
            }
        )

    for name, args in [
        ("say", {"text": "hi"}),
        ("nope", {}),
        ("act", {"lines": ["bogus"]}),
    ]:
        a, sess, backend, resolver, decider = agent()
        ev = LiveEvent(kind="tool_call", name=name, args=args, call_id="c1")
        await a._tool(ev)
        cases["tool_dispatch"].append(
            {
                "name": name,
                "replies": backend.replies,
                "trace": a.trace,
                "calls": a.metrics.tool_calls,
                "errors": a.metrics.errors,
            }
        )

    return cases


pathlib.Path("tests/corpus/live_agent_tools.json").write_text(json.dumps(asyncio.run(run()), indent=0, default=str))
print("written")
