"""Record the live agent class's answers before its rewrite."""

import json
import pathlib
import sys

sys.path.insert(0, "src")

from drishti.engine.live.agent import LiveAgent
from drishti.engine.live.base import Usage


class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def now(self):
        return self.t


class Sess:
    def __init__(self, t=100.0):
        self.clock = Clock(t)


class Backend:
    def __init__(self, fps=10.0, name="gemini", model="m-1"):
        self.max_fps = fps
        self.name = name
        self.model = model


class Resolver:
    stats = {"finds": 3, "misses": 1}


def make(fps=10.0, idle_gap=3.0, now=100.0):
    return LiveAgent(Sess(now), Backend(fps), Resolver(), None, idle_gap_s=idle_gap)


class Found:
    def __init__(self, label):
        self.label = label
        self.x = 1
        self.y = 2
        self.via = "ocr"


cases = {"frame_gap": [], "summary": [], "feed_audio": [], "ref": []}

scenarios = [
    ("idle", 10.0, 3.0, -1e9, -1e9, 0),
    ("speaking", 10.0, 3.0, 99.5, -1e9, 0),
    ("voice_edge", 10.0, 3.0, 99.0, -1e9, 0),
    ("tool_busy", 10.0, 3.0, -1e9, 97.0, 0),
    ("tool_edge", 10.0, 3.0, -1e9, 96.0, 0),
    ("task_running", 10.0, 3.0, -1e9, -1e9, 1),
    ("slow_backend", 2.0, 3.0, -1e9, -1e9, 0),
    ("very_slow_backend", 0.01, 3.0, -1e9, -1e9, 0),
    ("long_idle_gap", 10.0, 30.0, -1e9, -1e9, 0),
    ("zero_gap", 10.0, 0.0, -1e9, -1e9, 0),
]
for name, fps, gap, lv, lt, tasks in scenarios:
    a = make(fps=fps, idle_gap=gap, now=100.0)
    a.last_voice_t = lv
    a.last_tool_t = lt
    for _ in range(tasks):
        a.tasks.add(object())
    cases["frame_gap"].append(
        {
            "name": name,
            "fps": fps,
            "idle_gap": gap,
            "now": 100.0,
            "last_voice_t": lv,
            "last_tool_t": lt,
            "tasks": tasks,
            "gap": a.frame_gap(),
        }
    )

a = make(now=160.0)
cases["summary"].append({"name": "fresh", "started_t": 100.0, "now": 160.0, "summary": a.summary()})

b = make(now=160.0)
b.metrics.started_t = 100.0
b.metrics.frames_sent = 12
b.metrics.crops_sent = 3
b.metrics.audio_s = 4.5
b.metrics.tool_calls = [{"t": 1.0}, {"t": 2.0}]
b.metrics.decisions = 2
b.metrics.interrupts = 1
b.metrics.errors = [f"e{i}" for i in range(8)]
b.metrics.usage.add(Usage())
cases["summary"].append({"name": "used", "started_t": 100.0, "now": 160.0, "summary": b.summary()})

c = make()
for _ in range(505):
    c.feed_audio(b"\x00\x00" * 4)
cases["feed_audio"].append({"puts": 505, "queued": c.audio_q.qsize(), "maxsize": c.audio_q.maxsize})

d = make()
cases["ref"] = [{"label": f"f{i}", "key": d._ref(Found(f"f{i}"))} for i in range(3)]

pathlib.Path("tests/corpus/live_agent_class.json").write_text(json.dumps(cases, indent=0, default=str))
print("gaps:", [c["gap"] for c in cases["frame_gap"]])
print("summary keys:", sorted(cases["summary"][0]["summary"]))
print("feed:", cases["feed_audio"], "refs:", cases["ref"])
