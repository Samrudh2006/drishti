"""`run` and `write` ask every time, and the ask says what is about to happen.

Measured on the tree before this change, through the gate: `run "rm -rf /"` was allowed
with nobody asked, and so were `run "echo hi"`, `run "sudo shutdown now"` and
`write "/tmp/x" "hi"`. The deny list in `gate_rules.DENY_TEXT` is consulted for text that
is *typed* - `rule_check`'s `TEXT_VERBS` branch - and a `run` line never reaches it, so the
list was not even doing the job it looked like it was doing for this verb.

That is the shape to fix: the ask must not depend on the words in the command. A deny list
is written in advance against someone who chooses the text at the moment of the attack, and
Drishti's instructions come from a screen that is not our data - a page, an email, a PDF,
a file name. So the verb asks because it acts, every time, and the sentence carries the
command or the path so a person can decide.
"""

from __future__ import annotations

import asyncio
from typing import Any

from drishti.engine.commands import Command, parse_line
from drishti.engine.safety import SafetyGate
from drishti.engine.types import Frame

JPEG = b"\xff\xd8\xff\xd9"


def verdict_for(line: str) -> tuple[int, str]:
    """(how many times this line asked, the sentence it asked with)."""
    gate = SafetyGate(decider=None, live=True)
    asked: list[str] = []

    async def hook(cmd: Any, verdict: Any) -> bool:
        asked.append(verdict.reason)
        gate.confirm_how = "terminal"
        return True

    gate.confirm = hook
    cmd = parse_line(line)
    assert isinstance(cmd, Command), line
    asyncio.run(gate.check(cmd, Frame(jpeg=JPEG, width=320, height=200, t=0.0), targets=[]))
    return len(asked), (asked[0] if asked else "")


def test_a_run_line_asks_once() -> None:
    """Mutation: remove the `run` branch from `rule_check` and this reads 0."""
    assert verdict_for('run "echo hi"')[0] == 1


def test_a_destructive_run_line_asks_too() -> None:
    """The point of the change: it asks because it runs, not because it matched a list.

    On the tree before this, `run "rm -rf /"` was allowed with nobody asked.
    """
    assert verdict_for('run "rm -rf /"')[0] == 1


def test_a_write_line_asks_once() -> None:
    """Mutation: remove the `write` branch and this reads 0."""
    assert verdict_for('write "notes.txt" "hello"')[0] == 1


def test_a_write_outside_the_working_directory_asks_too() -> None:
    """A path that leaves the folder it started in is the same verb and the same ask."""
    assert verdict_for('write "../outside/notes.txt" "hello"')[0] == 1


def test_the_ask_names_the_command_it_will_run() -> None:
    """An ask that says "about to run a command" is a dialog nobody can answer.

    Mutation: drop the text from the sentence and this fails while the count still reads 1,
    which is the difference between a gate and a formality.
    """
    count, said = verdict_for('run "git status"')
    assert count == 1
    assert "git status" in said


def test_the_ask_names_the_path_it_will_write() -> None:
    count, said = verdict_for('write "notes.txt" "hello"')
    assert count == 1
    assert "notes.txt" in said


def test_a_line_that_runs_nothing_asks_nobody() -> None:
    """Mutation: ask for every line and this reads 1."""
    assert verdict_for('say "hello"')[0] == 0


def test_the_question_a_person_reads_carries_the_command_and_why() -> None:
    """The summary a person answers says what will run and what it costs.

    The raw line alone says what will run; the reason says why anyone should care. Both,
    and on a surface that is not the bound desktop pill: `required` is what makes a
    question exclusive to that pill, and a run line must still be askable on a phone or
    an older client rather than refused there.
    """
    from drishti.engine import confirmwire

    class Pill:
        ws = object()
        displays: dict[int, dict[str, Any]] = {1: {}}
        capabilities: set[str] = set()
        cmd_id = "c_1"

        class clock:  # noqa: N801 - the shape confirmwire reads
            @staticmethod
            def now() -> float:
                return 1.0

        def __init__(self) -> None:
            self.asked: list[dict[str, Any]] = []

        async def label(self, text: str) -> None:
            pass

        async def request(self, key: str, kind: str, timeout: float, **payload: Any) -> dict[str, Any]:
            self.asked.append({"kind": kind, **payload})
            return {"approved": True}

    session = Pill()
    cmd = parse_line('run "git status"')
    assert isinstance(cmd, Command)
    asyncio.run(confirmwire.ask(session, cmd, SafetyGate(decider=None, live=True).rule_check(cmd), set()))
    [asked] = session.asked
    assert "git status" in asked["summary"]
    assert "in a shell" in asked["summary"]  # the sentence, not only the line
