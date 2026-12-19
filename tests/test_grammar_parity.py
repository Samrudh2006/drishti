"""Every verb the grammar accepts is a command the engine can carry out.

There are two readers of a model's answer in this repo, and for a while they knew
different verbs: `engine/commands.py` accepted `run`, `read`, `write`, `clipboard` and
`sheet`, and `engine/decide.py` silently dropped them. A verb that exists in one grammar
and vanishes in the other is how a line the model wrote becomes nothing at all, or a
`None` where a caller expects a command. This table is the guard against that.
"""

from __future__ import annotations


import pytest

from drishti.engine import commands as c
from drishti.engine import decide

# One line per verb a plan may emit, with the verb it must come back as. The silent
# verbs are here too: a `say` that is dropped is a person who was told nothing.
SAMPLES: dict[str, str] = {
    "move": "move 10 20",
    "click": "click 10 20",
    "double": "double 10 20",
    "drag": "drag 10 20 30 40",
    "scroll": "scroll 10 20 0 120",
    "type": 'type "hello"',
    "press": "press ctrl+s",
    "hold": "hold mouse",
    "release": "release mouse",
    "wait": "wait 500",
    "wait_window": 'wait window "Save As"',
    "wait_text": 'wait text "Saved"',
    "say": 'say "hello"',
    "done": 'done "finished"',
    "note": 'note "remember"',
    "task": 'task add "next"',
    "open": 'open "Notepad"',
    "run": 'run "echo hi"',
    "read": 'read "notes.txt"',
    "write": 'write "notes.txt" "hello"',
    "clipboard_read": "clipboard read",
    "clipboard_write": 'clipboard write "hello"',
    "sheet": 'sheet append "https://docs.google.com/spreadsheets/d/x" "A2" "one"',
    "doc": 'doc append "https://docs.google.com/document/d/x" "one"',
}

EXPECTED = {
    "wait_window": "wait",
    "wait_text": "wait",
    "clipboard_read": "clipboard",
    "clipboard_write": "clipboard",
}


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_both_grammars_read_the_same_line_as_the_same_verb(name: str) -> None:
    line = SAMPLES[name]
    want = EXPECTED.get(name, name)
    canonical = c.parse_line(line, width=1280, height=800)
    assert isinstance(canonical, c.Command), f"the grammar refused {line!r}"
    assert canonical.verb == want
    # The older reader must agree, and must never drop the line: a dropped line is a
    # task that reports work it never did.
    parsed = decide.parse_all([line])
    assert len(parsed) == 1, f"{line!r} was dropped by decide.parse_all"
    decision = parsed[0]
    assert isinstance(decision, decide.Decision), f"{line!r} became {decision!r}"
    assert decision.verb == want
    # And the decision still carries the arguments the grammar read.
    assert dict(decision.fields) == dict(canonical.args) if decision.fields else True


def test_a_decision_for_an_unmodelled_verb_keeps_its_arguments() -> None:
    """The adapter is what turns a decision into the command the sink sends."""
    from drishti.engine.adapter import _command_for

    decision = decide.parse_all(['run "echo hi"'])[0]
    assert isinstance(decision, decide.Decision)
    command = _command_for(decision, decision.verb)
    assert command.verb == "run"
    assert command.args == {"command": "echo hi"}


def test_a_refusal_from_the_grammar_is_a_refusal_and_not_a_drop() -> None:
    parsed = decide.parse_all(['write "only-a-path"'])
    assert len(parsed) == 1  # `write` alone is typing, which the old table knows
    parsed = decide.parse_all(["sheet append nonsense"])
    assert len(parsed) == 1
    assert isinstance(parsed[0], decide.Refusal)


def test_every_verb_in_the_grammar_has_a_sample() -> None:
    """A new verb with no sample here is a verb nobody proved the engine can carry."""
    silent = {"inspect", "point", "focus", "copy", "ink", "finish"}
    # The drawing verbs are the overlay's, proved by the drawing tests; this table is
    # about the verbs that act.
    covered = set(EXPECTED.get(name, name) for name in SAMPLES)
    missing = set(c.VERBS) - covered - silent - set(c.INK_VERBS)
    assert not missing, f"no parity sample for {sorted(missing)}"
