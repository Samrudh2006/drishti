"""The recovery that clears text asks the gate, because it presses Ctrl+A then Backspace.

`OurBrain._remove_text` is the path that runs when text landed in a control that is not a
field: it selects the field's contents and deletes them. Both presses went to
`self.executor.execute` with no gate, no question and no token, and `backspace` on
content is in `committing.py`'s destroy class. So a model that typed into the wrong
control could clear it without anyone being asked, and every job stayed green because no
test looked at that path.

These two tests are the ones that fail on the tree before the fix - the first because the
gate was never asked, the second because a refusal was ignored and the presses went out
anyway - and pass once `_refused` is called for each press.
"""

from __future__ import annotations

from typing import Any

from drishti.act.executor import ExecResult
from drishti.engine.adapter import OurBrain


class Recorder:
    """An executor that records what reached it and posts nothing."""

    def __init__(self) -> None:
        self.calls: list[Any] = []

    async def execute(self, cmd: Any, frame: Any = None) -> ExecResult:
        self.calls.append(cmd)
        return ExecResult(cmd, posted_t=0.0)


def test_the_adapters_undo_path_asks_the_gate() -> None:
    """Mutation: remove the `_refused` call from `_remove_text` and this fails.

    Red on the tree before the fix, on purpose: the two presses reached the executor with
    the gate never asked.
    """
    adapter = object.__new__(OurBrain)
    adapter.executor = Recorder()
    asked: list[str] = []

    def gate(cmd: Any, frame: Any) -> None:
        asked.append(cmd.raw)
        return None

    adapter._gate = gate
    adapter._remove_text(None)
    assert asked == ["press ctrl+a", "press backspace"]
    assert [c.raw for c in adapter.executor.calls] == ["press ctrl+a", "press backspace"]


def test_a_refusal_from_the_gate_stops_the_undo() -> None:
    """Mutation: ignore the `_refused` answer and the presses are posted anyway."""
    adapter = object.__new__(OurBrain)
    adapter.executor = Recorder()
    adapter._gate = lambda cmd, frame: "Drishti does not act in terminal or shell windows"
    said = adapter._remove_text(None)
    assert "terminal" in said
    assert adapter.executor.calls == []
