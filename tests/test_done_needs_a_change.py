"""Done is a claim until the screen agrees with it.

The shipped loop refuses a done whose last action changed nothing on screen, then
asks a verifier and treats no verdict as unverified. Ours accepted a done as soon
as any step counted. This is the first half of that port: the frame-change refusal,
with the distinction the shipped version does not spell out but needs - "the screen
did not change" is a refusal, and "nothing could tell whether it changed" is
unverified, never a pass.
"""

from __future__ import annotations

from typing import Any

from drishti.engine.decide import parse
from drishti.engine.gate import Frame
from drishti.engine.loop import EngineLoop, Outcome


class Frames:
    def __init__(self, frames: list[Frame]) -> None:
        self.frames = frames
        self.index = 0

    def newest(self) -> Frame | None:
        if not self.frames:
            return None
        frame = self.frames[min(self.index, len(self.frames) - 1)]
        self.index += 1
        return frame


def frame() -> Frame:
    return Frame(width=1000, height=800, meta={"windows": 3, "changed_rect": [0, 0, 900, 700]})


def decision(line: str) -> Any:
    parsed = parse(line)
    assert parsed is not None
    return parsed


def engine_with(moved: bool | None, turns: list[list[Any]]) -> tuple[EngineLoop, list[str]]:
    script = list(turns)
    executed: list[str] = []

    def decide(frame: Frame, task: str, said: Any, turn: Any = None) -> list[Any]:
        return script.pop(0) if script else [decision('done "finished"')]

    def execute(item: Any) -> Outcome:
        executed.append(item.summary())
        return Outcome(True, verified=True)

    return (
        EngineLoop(
            capture=Frames([frame()] * 40),
            decide=decide,
            execute=execute,
            max_steps=10,
            changed=lambda: moved,
        ),
        executed,
    )


def test_a_done_with_no_change_on_screen_is_refused() -> None:
    engine, _ = engine_with(False, [[decision("click 10 20")], [decision('done "opened it"')]])
    run = engine.run("open it")
    assert not run.finished, "a done with an unchanged screen was accepted"
    assert run.stopped == "done with an unchanged screen"
    assert "did not change" in run.detail
    assert any("screen has not changed" in line for line in run.said), "the refusal was not fed back to the model"


def test_a_done_that_cannot_be_checked_is_unverified_not_a_pass() -> None:
    engine, _ = engine_with(None, [[decision("click 10 20")], [decision('done "opened it"')]])
    run = engine.run("open it")
    assert not run.finished, "an unreadable screen was treated as a change"
    assert run.stopped == "done with an unreadable screen"


def test_a_done_after_a_change_is_accepted() -> None:
    engine, _ = engine_with(True, [[decision("click 10 20")], [decision('done "opened it"')]])
    run = engine.run("open it")
    assert run.finished
    assert run.done_summary == "opened it"


def test_without_a_change_check_the_old_behaviour_stands() -> None:
    """The check runs only when the caller can see the screen: no callable, no claim."""
    turns = [[decision("click 10 20")], [decision('done "opened it"')]]
    script = list(turns)
    engine = EngineLoop(
        capture=Frames([frame()] * 40),
        decide=lambda frame, task, said, turn=None: script.pop(0) if script else [decision('done "finished"')],
        execute=lambda item: Outcome(True, verified=True),
        max_steps=10,
    )
    run = engine.run("open it")
    assert run.finished


# -- through the brain, with a ring that really hands out new frames ----------


class Advancing:
    """A ring whose newest frame really is new each time it is asked.

    The parity test double hands back the same frame for the whole run, which is why
    it could never exercise a check about change. This one advances its sequence and
    says, in the frame's own meta, whether anything moved.
    """

    def __init__(self, moves: bool) -> None:
        self.moves = moves
        self.seq = 0

    def newest(self):  # noqa: ANN201
        from drishti.engine.types import Frame as VendoredFrame

        self.seq += 1
        return VendoredFrame(
            jpeg=b"",
            width=320,
            height=200,
            t=float(self.seq),
            seq=self.seq,
            changed=self.moves,
            meta={"windows": 1, "changed_rect": [0, 0, 320, 200] if self.moves else []},
        )

    def latest(self, n: int = 1):  # noqa: ANN201
        return [self.newest()]

    async def wait_first(self, timeout: float = 5.0):  # noqa: ANN201
        return self.newest()


def _brain(moves: bool, lines: list[list[str]]):  # noqa: ANN202
    from drishti.clock import SessionClock
    from drishti.engine.adapter import OurBrain
    from drishti.engine.safety import SafetyGate
    from drishti.engine.tasks import TaskStore
    from drishti.killswitch import KillSwitch

    from tests.test_engine_vendored_parity import BrainConfig, Provider, Sink

    brain = OurBrain(
        provider=Provider(lines),
        decider=None,
        ring=Advancing(moves),
        executor=Sink(),
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(dry_run=False, verify_done=False, max_turns=4, early_done_threshold=None),
        printer=lambda message: None,
    )
    brain.config.done_needs_change = True
    return brain


def test_a_done_on_a_still_screen_never_reports_done() -> None:
    import asyncio

    brain = _brain(False, [["click 10 20"], ['done "opened it"']])
    result = asyncio.run(brain.run("open it"))
    assert result.status != "done", f"a still screen finished a task: {result}"


def test_a_done_after_a_change_reports_done() -> None:
    import asyncio

    brain = _brain(True, [["click 10 20"], ['done "opened it"']])
    result = asyncio.run(brain.run("open it"))
    assert result.status == "done", result


class Reacting(Advancing):
    """A ring that is still for a moment and then reacts, like a real app.

    The wait must end on the first changed frame, not sleep out the timeout, and a
    frame that arrived before the action must never count as its reaction.
    """

    def __init__(self, still_polls: int) -> None:
        super().__init__(False)
        self.still_polls = still_polls
        self.polls = 0

    def newest(self):  # noqa: ANN201
        self.polls += 1
        self.moves = self.polls > self.still_polls
        return super().newest()


def test_the_wait_ends_on_the_first_changed_frame() -> None:
    import asyncio
    import time as clock

    from drishti.clock import SessionClock
    from drishti.engine.adapter import OurBrain
    from drishti.engine.safety import SafetyGate
    from drishti.engine.tasks import TaskStore
    from drishti.killswitch import KillSwitch
    from tests.test_engine_vendored_parity import BrainConfig, Provider, Sink

    ring = Reacting(still_polls=4)
    brain = OurBrain(
        provider=Provider([["click 10 20"], ['done "opened it"']]),
        decider=None,
        ring=ring,
        executor=Sink(),
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(dry_run=False, verify_done=False, max_turns=4, early_done_threshold=None),
        printer=lambda message: None,
    )
    brain.config.done_needs_change = True
    brain.config.app_response_timeout_s = 5.0
    started = clock.monotonic()
    result = asyncio.run(brain.run("open it"))
    took = clock.monotonic() - started
    assert result.status == "done", result
    # Half the timeout this test sets: a run that slept it out takes 5.0 s, and a run that
    # ends on the change takes a fraction of a second. 2.0 was a number with no relation
    # to the timeout beside it.
    assert took < brain.config.app_response_timeout_s / 2, (
        f"the wait slept out the timeout instead of ending on the change: {took:.1f}s"
    )


# -- the switch itself ------------------------------------------------------
#
# The check was written, tested and then off in every live session: the adapter
# read `done_needs_change` off the config the session hands the brain, the session
# built that config without the field, and the read fell back to False. Two names
# and a silent default is how a check ends up half-on, so these three pin the
# switch: it is on when nothing sets it, it is on the object the engine reads, and
# every place that builds that object carries it.


def test_the_switch_is_on_when_nothing_sets_it() -> None:
    from drishti.brain.loop import BrainConfig as TheBrainConfig
    from drishti.config import Config

    assert TheBrainConfig().done_needs_change is True
    assert Config().done_needs_change is True
    assert "done_needs_change" in TheBrainConfig.__dataclass_fields__


def test_every_brain_config_in_the_source_carries_the_switch() -> None:
    """A construction site that forgets the field turns the check off in silence.

    The session and the CLI both build the config the engine reads. A keyword scan
    rather than an attribute check, because the defect was a missing keyword at one
    of two call sites, not a wrong default at either.
    """
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "src" / "drishti"
    sites: list[tuple[str, int, bool]] = []
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name != "BrainConfig":
                continue
            carries = any(keyword.arg == "done_needs_change" for keyword in node.keywords)
            # A bare `BrainConfig()` takes every default, and the default is on.
            # A config built with some keywords has chosen to spell itself out and
            # must then say what the done check does, or the field is silently
            # absent from the object the engine reads.
            if node.keywords:
                sites.append((str(path.relative_to(root)), node.lineno, carries))
    assert sites, "no spelled-out BrainConfig construction found: the scan is broken, not the code"
    missing = [(where, line) for where, line, carries in sites if not carries]
    assert not missing, f"BrainConfig built without the done switch at {missing}"


def test_the_adapter_asks_for_the_change_check_by_default(monkeypatch: Any) -> None:
    """With a config that has the field, the loop is given a change check.

    A wiring test: the frame-change refusal only exists if `changed` reaches the
    loop, and that is the one thing the suite could not tell while the switch read
    False everywhere.
    """
    import asyncio
    from types import SimpleNamespace

    from drishti.brain.loop import BrainConfig as TheBrainConfig
    from drishti.clock import SessionClock
    from drishti.engine import adapter as adapter_module
    from drishti.engine.adapter import OurBrain
    from drishti.engine.safety import SafetyGate
    from drishti.engine.tasks import TaskStore
    from drishti.killswitch import KillSwitch
    from tests.test_engine_vendored_parity import Provider, Ring, Sink

    seen: dict[str, Any] = {}

    class Captured:
        def __init__(self, **kwargs: Any) -> None:
            seen.update(kwargs)

        def run(self, task: str) -> Any:
            # Every field the adapter reads off a run: the turns the model was
            # asked, the model's name when a call failed, and the refusals that
            # never reached the client. A production run always carries them, so
            # the double models the interface rather than the adapter growing
            # defaults for a run that does not exist.
            return SimpleNamespace(
                stopped="done",
                steps=[],
                said=["looked"],
                done_summary="looked",
                index=0,
                detail="",
                turns=1,
                model="",
                refusals=[],
            )

    monkeypatch.setattr(adapter_module, "EngineLoop", Captured)
    brain = OurBrain(
        provider=Provider([]),
        decider=None,
        ring=Ring(),
        executor=Sink(),
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=TheBrainConfig(),
        printer=lambda message: None,
    )
    asyncio.run(brain.run("look at it"))
    assert seen.get("changed") is not None, "the loop was built without a change check"
    assert type(seen["capture"]).__name__ == "_LiveFrames"


# -- the shape that hid it --------------------------------------------------
#
# `getattr(self.config, "done_needs_change", False)` is how the check went off
# without an error anywhere: the object the engine read never had the field, and
# a getattr with a default answers instead of raising. This scan reads the source
# for that pattern against the config class each module actually holds, so the
# next read of a field that lives on the other object fails here.
#
# The entries below are reads that exist today. Each one is a setting the object
# does not carry, so it silently answers its default. They are listed rather than
# changed in this commit: fixing them changes what the model is told or which
# directory a file lands in, which is not the done check's business tonight.

# Empty on purpose, and it stays that way by failing: every read this scan found
# when it was written has been fixed - the language hint reads `language`, the
# pointer lane is stated as False rather than read, direct_tools and artifact_dir
# are carried on the brain config, and the queue_split guard was dead code and is
# gone. A new read of a field the object does not have fails here.
KNOWN_SILENT_READS: dict[tuple[str, str], str] = {}


def test_no_read_falls_back_past_a_field_the_object_does_not_have() -> None:
    import ast
    from pathlib import Path

    from drishti.brain.loop import BrainConfig as TheBrainConfig
    from drishti.config import Config

    fields = {
        "engine": set(TheBrainConfig.__dataclass_fields__),
        "server/session.py": set(Config.__dataclass_fields__),
    }
    root = Path(__file__).resolve().parents[1] / "src" / "drishti"
    found: set[tuple[str, str]] = set()
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        expected = fields["server/session.py"] if relative == "server/session.py" else None
        if expected is None and relative.startswith("engine/"):
            expected = fields["engine"]
        if expected is None:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "getattr"):
                continue
            if len(node.args) < 3:
                continue
            target, name = node.args[0], node.args[1]
            if not (isinstance(target, ast.Attribute) and target.attr in ("config", "cfg")):
                continue
            if not isinstance(name, ast.Constant) or not isinstance(name.value, str):
                continue
            if name.value not in expected:
                found.add((relative, name.value))
    unexpected = found - set(KNOWN_SILENT_READS)
    assert not unexpected, (
        "a getattr with a default reads a field this config object does not have, which "
        f"answers silently instead of failing: {sorted(unexpected)}"
    )
    stale = set(KNOWN_SILENT_READS) - found
    assert not stale, f"these reads are gone from the source, so drop them from the list: {sorted(stale)}"


def test_every_brain_config_site_passes_the_verdict_switch() -> None:
    """A field on the object the loop reads and not on the object the caller builds.

    That is exactly how the frame check was off in every live session while the config
    said it was on, and how the model tier's field first landed: the loop could read it
    and no caller could set it. So: wherever a BrainConfig is built with the done
    switch, it must carry the verdict switch too, and a missing passthrough fails here
    instead of defaulting quietly at runtime.
    """
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "src" / "drishti"
    sites: list[tuple[str, set[str]]] = []
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", "") or getattr(node.func, "attr", "")
            if name != "BrainConfig":
                continue
            keywords = {keyword.arg for keyword in node.keywords if keyword.arg}
            sites.append((path.relative_to(root).as_posix(), keywords))
    assert sites, "no BrainConfig construction found: this test would pass for nothing"
    missing = [
        (where, sorted(keywords))
        for where, keywords in sites
        if "done_needs_change" in keywords and "done_model_verdict" not in keywords
    ]
    assert not missing, f"a BrainConfig site does not carry the verdict switch: {missing}"


def test_the_config_a_caller_builds_carries_the_verdict_switch() -> None:
    from drishti.config import Config
    from drishti.brain.loop import BrainConfig

    config = Config()
    assert hasattr(config, "done_model_verdict"), "Config has no verdict switch to set"
    assert config.done_model_verdict is False, "the model tier is on: it is not affordable"
    assert hasattr(BrainConfig(), "done_model_verdict")


def test_the_change_check_writes_the_numbers_it_answered_from(capsys) -> None:
    """A run that ends "unreadable" must say whether no frame arrived or none moved.

    On a Windows runner a run ended with that stop reason and the log said only that
    the screen could not be read. Two different faults look identical from outside:
    no newer frame at all (the client sent nothing) and a newer frame with nothing on
    it. The check now writes its two sequence numbers and its answer to the trace, so
    the next run's log names which one it was.
    """
    import time
    from types import SimpleNamespace

    from drishti.capture.ring import FrameRing
    from drishti.engine.adapter import OurBrain
    from drishti.engine.types import Frame

    ring = FrameRing(8)
    ring.push(
        Frame(width=64, height=64, jpeg=b"\xff\xd8same\xff\xd9", t=time.time(), display=1, meta={}),
        seq=1,
    )
    brain = object.__new__(OurBrain)
    brain.ring = ring
    brain.config = SimpleNamespace(app_response_timeout_s=0.2)
    brain._min_area = lambda: 0.004

    changed = brain._changed_since(brain._next_frame())
    capsys.readouterr()
    answer = changed()
    assert answer.verdict is None
    assert answer.state == "no-newer-frame", answer.state
    traced = capsys.readouterr().out
    assert "change check:" in traced, f"the check said nothing about its own answer: {traced!r}"
    assert "start_seq=1" in traced and "newer=False" in traced and "moved=None" in traced, traced
    assert "state=no-newer-frame" in traced, traced
