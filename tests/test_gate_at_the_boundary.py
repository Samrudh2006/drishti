"""The gate at the boundary: a state-changing line is refused where it would be sent.

`EngineAdapter._refused` asked the gate, and it was one call site among several. The
recovery in `_remove_text` reached the executor twice without it - Ctrl+A and then
Backspace on whatever has focus - and `EngineAdapter._gate` answers None when no
session gate is attached, which is the default. So "the model cannot get past the gate"
rested on every call site remembering.

What these tests hold is the arrangement that replaces it: `SafetyGate.finalize` issues
a pass for the exact bytes it allowed (`engine/gatepass.py`), the sink the loop is given
spends that pass once (`engine/gated.py`), and a state-changing line that arrives
without one never reaches the machine.

Each docstring names the mutation that makes its test fail, so the claim can be checked
rather than trusted.
"""

from __future__ import annotations

import asyncio
import inspect
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from drishti.act.executor import ExecResult
from drishti.engine.commands import Command
from drishti.engine.gatepass import Passes
from drishti.engine.gated import GatedSink
from drishti.engine.safety import SafetyGate, Verdict

ROOT = Path(__file__).resolve().parents[1]


class Recorder:
    """A sink that records what reached it and posts nothing."""

    def __init__(self) -> None:
        self.calls: list[Any] = []

    async def execute(self, cmd: Any, frame: Any = None) -> ExecResult:
        self.calls.append(cmd)
        return ExecResult(cmd, posted_t=0.0)


def line(verb: str, raw: str, **args: Any) -> Command:
    return Command(verb=verb, args=dict(args), raw=raw)


def gated(sink: Any, passes: Passes | None = None, session: Any = None) -> GatedSink:
    return GatedSink(sink, gate=SimpleNamespace(passes=passes or Passes()), session=session)


def test_the_wrapper_takes_no_verdict() -> None:
    """Mutation: add `verdict=None`, or `**kwargs`, to `execute` and this fails.

    A parameter a caller could use to say "this one is fine" is the arrangement this
    replaces, one step further in. A rule about it in a docstring is not a test.
    """
    params = list(inspect.signature(GatedSink.execute).parameters.values())
    assert [p.name for p in params] == ["self", "cmd", "frame"]
    assert not any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params)


def test_a_line_with_no_pass_is_refused_at_the_sink() -> None:
    """Mutation: delete the pass check in `GatedSink.execute` and the click is posted."""
    sink = Recorder()
    result = asyncio.run(gated(sink).execute(line("click", "click 10 10", x=10, y=10)))
    assert result.error is not None and result.error.startswith("no_gate_pass")
    assert result.safety is True
    assert sink.calls == []


def test_a_line_that_changes_nothing_needs_no_pass() -> None:
    """Mutation: gate every verb rather than the state-changing ones and this fails.

    A `say` changes nothing on the machine, and refusing it would make the gate the
    reason a run cannot speak.
    """
    sink = Recorder()
    result = asyncio.run(gated(sink).execute(line("say", 'say "hello"', text="hello")))
    assert result.error is None
    assert sink.calls != []


def test_a_pass_the_gate_issued_is_spent_once() -> None:
    """Mutation: stop popping the pass in `Passes.spend` and the second line runs."""
    passes = Passes()
    sink = Recorder()
    cmd = line("click", "click 10 10", x=10, y=10)
    cmd.gate_pass = passes.issue(cmd, Verdict("allow", "fine"))
    first = asyncio.run(gated(sink, passes).execute(cmd))
    second = asyncio.run(gated(sink, passes).execute(cmd))
    assert first.error is None
    assert second.error is not None and second.error.startswith("no_gate_pass")
    assert sink.calls == [cmd]


def test_a_pass_does_not_cover_a_different_line() -> None:
    """Mutation: drop the `as_written` comparison and any line spends any pass."""
    passes = Passes()
    sink = Recorder()
    approved = line("press", "press Send")
    other = line("press", "press Delete")
    other.gate_pass = passes.issue(approved, Verdict("allow", "fine"))
    result = asyncio.run(gated(sink, passes).execute(other))
    assert result.error is not None and result.error.startswith("no_gate_pass")
    assert sink.calls == []


def test_the_gate_issues_the_pass_for_state_changing_lines_only() -> None:
    """Mutation: remove the issue in `SafetyGate.finalize` and the click is refused."""
    gate = SafetyGate(decider=None, live=False)
    click = line("click", "click 10 10", x=10, y=10)
    asyncio.run(gate.finalize(click, Verdict("allow", "ordinary work")))
    assert click.gate_pass
    said = line("say", 'say "hello"', text="hello")
    asyncio.run(gate.finalize(said, Verdict("allow", "ordinary work")))
    assert said.gate_pass == ""


def test_the_decision_is_written_down(tmp_path: Path) -> None:
    """Mutation: remove the record in `GatedSink._write` and the journal has none.

    The line is the exact bytes the decision was about, because the value of the
    record is that a later reader can tell what was actually sent.
    """
    session = SimpleNamespace(cfg=SimpleNamespace(runs_dir=str(tmp_path)))
    passes = Passes()
    sink = Recorder()
    allowed = line("press", "press Save")
    allowed.gate_pass = passes.issue(
        allowed, Verdict("allow", "ordinary work", tier="changing"), answer="attested", confirm_id="c_000000000001"
    )
    asyncio.run(gated(sink, passes, session).execute(allowed))
    asyncio.run(gated(sink, passes, session).execute(line("press", "press Delete")))

    rows = [json.loads(raw) for raw in (tmp_path / "journal.jsonl").read_text(encoding="utf-8").splitlines()]
    safety = [
        row["action"]["safety"] for row in rows if isinstance(row.get("action"), dict) and "safety" in row["action"]
    ]
    assert [item["action"] for item in safety] == ["allow", "deny"]
    assert safety[0]["as_written"] == "press Save"
    assert rows[0]["line"] == "press Save"
    assert safety[0]["answer"] == "attested"
    assert safety[0]["tier"] == "changing"


def test_the_wrapper_never_asks_the_person() -> None:
    """The ask stays where a person answers it; the boundary only spends a pass.

    Mutation: make `GatedSink.execute` call `gate.check(...)` and this fails. Two
    things would follow, both wrong: a person asked twice for one line, and an ask
    from a component that has no question to show.
    """

    class Gate:
        passes = Passes()

        def __getattr__(self, name: str) -> Any:
            raise AssertionError(f"the wrapper asked the gate for {name!r}")

    sink = Recorder()
    cmd = line("click", "click 10 10", x=10, y=10)
    cmd.gate_pass = Gate.passes.issue(cmd, Verdict("allow", "fine"))
    result = asyncio.run(GatedSink(sink, gate=Gate()).execute(cmd))
    assert result.error is None
    assert sink.calls == [cmd]


def test_the_terminal_run_records_too(tmp_path: Path) -> None:
    """Mutation: build the wrapper without `runs_dir` in `cli.py` and `drishti run` is silent.

    Two entry points, one record. The window path reads the folder off the session; the
    terminal path has no session, so the folder is passed in. A record that exists on one
    path and not the other is the asymmetry this test exists to stop coming back.
    """
    passes = Passes()
    cmd = line("press", "press Save")
    cmd.gate_pass = passes.issue(cmd, Verdict("allow", "ordinary work"))
    asyncio.run(GatedSink(Recorder(), gate=SimpleNamespace(passes=passes), runs_dir=str(tmp_path)).execute(cmd))
    rows = [json.loads(raw) for raw in (tmp_path / "journal.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows and rows[0]["line"] == "press Save"
    source = (ROOT / "src" / "drishti" / "cli.py").read_text(encoding="utf-8")
    assert "GatedSink(executor, gate=gate, runs_dir=" in source


def test_the_sink_the_session_hands_the_brain_is_gated() -> None:
    """Mutation: pass `sink` instead of the gated one and the loop gets the raw sink.

    A construction fact, checked where it is built: the loop is never handed the object
    that posts.
    """
    source = (ROOT / "src" / "drishti" / "server" / "session.py").read_text(encoding="utf-8")
    assert "executor=GatedSink(sink, gate=gate, session=self)" in source
    assert "executor=sink," not in source
