"""`open` asks when the name cannot be resolved to something that only shows a document.

The brain hands `open` to the client, so the honest answer comes from a resolver that
describes the client's machine. Two failures ask, and they ask the same way: a name nobody
can resolve, and a name that resolves to a program. The types are matched against the
resolved path, never the typed word, so `open setup` and `open myapp.exe` get one answer.
"""

from __future__ import annotations

import asyncio
from typing import Any

from drishti.engine.commands import Command, parse_line
from drishti.engine.safety import SafetyGate
from drishti.engine.types import Frame

JPEG = b"\xff\xd8\xff\xd9"


def asked_for(line: str, resolves: str | None = None, resolver: bool = True) -> list[str]:
    gate = SafetyGate(decider=None, live=True)
    said: list[str] = []

    async def hook(cmd: Any, verdict: Any) -> bool:
        said.append(verdict.reason)
        gate.confirm_how = "terminal"
        return True

    gate.confirm = hook
    if resolver:
        async def resolve(target: str) -> str | None:
            return resolves

        gate.open_resolver = resolve
    cmd = parse_line(line)
    assert isinstance(cmd, Command), line
    asyncio.run(gate.check(cmd, Frame(jpeg=JPEG, width=320, height=200, t=0.0), targets=[]))
    return said


def test_a_program_asks_and_the_question_names_it() -> None:
    """Mutation: drop `runs_when_opened` and this reads 0."""
    said = asked_for('open "myapp"', resolves="/opt/thing/myapp.exe")
    assert len(said) == 1
    assert "myapp.exe" in said[0]
    assert "runs a program" in said[0]


def test_a_document_does_not_ask() -> None:
    assert asked_for('open "notes"', resolves="/home/sam/notes.txt") == []


def test_an_installed_app_does_not_ask() -> None:
    assert asked_for('open "Notepad"', resolves="/usr/bin/notepad") == []


def test_a_name_nobody_can_resolve_asks() -> None:
    """`I cannot tell what this is` and `this could run` get the same answer."""
    said = asked_for('open "mystery"', resolves=None)
    assert len(said) == 1
    assert "cannot be checked" in said[0]


def test_no_resolver_at_all_asks() -> None:
    """A client on another machine: nothing here describes the machine that will open it."""
    # A name no machine has. "Notepad" resolves on Windows from the machine's own Start
    # Menu, so the gate correctly did not ask and this test read 0 (run 50879539951,
    # shard 4). The question here is what happens when nothing can resolve the name.
    assert len(asked_for('open "no-such-app-anywhere-42"', resolver=False)) == 1


def test_the_word_and_the_file_get_the_same_answer() -> None:
    """The pair that proves the set is applied to the resolved path, not the spelling."""
    short = asked_for('open "myapp"', resolves="/opt/thing/myapp.exe")
    long = asked_for('open "myapp.exe"', resolves="/opt/thing/myapp.exe")
    assert len(short) == 1 and len(long) == 1
    assert short == long
