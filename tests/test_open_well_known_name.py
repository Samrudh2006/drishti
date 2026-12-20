"""`open "Notepad"` opens Notepad, and a name nobody can resolve still asks.

The gate asked about every `open` whose name nothing could resolve, and after the app
index moved behind a walk that costs seconds cold, that was every first `open` of a run.
In a client with no confirmation window the ask is a dead end: nothing happens and the
person is told why they cannot proceed. So a name Windows itself can name - App Paths,
PATH, the standard install roots - is resolved without the index and opened, and a name
that resolves to nothing is still asked about.

Both directions are pinned here, and the lookup takes its three sources as arguments so
the Windows answer can be proved on any machine.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from drishti import opening
from drishti.engine.commands import Command, parse_line
from drishti.engine.safety import SafetyGate
from drishti.engine.types import Frame
from drishti.launcher import quick_lookup

JPEG = b"\xff\xd8\xff\xd9"


def test_the_app_paths_registry_answers_first() -> None:
    found = quick_lookup(
        "notepad",
        app_paths=lambda name: r"C:\Windows\notepad.exe" if name.lower() == "notepad.exe" else "",
        which=lambda name: "",
        roots=(),
        exists=lambda path: path == r"C:\Windows\notepad.exe",
    )
    assert found == r"C:\Windows\notepad.exe"


def test_path_answers_when_the_registry_has_nothing() -> None:
    found = quick_lookup(
        "code",
        app_paths=lambda name: "",
        which=lambda name: "/usr/bin/code" if name == "code" else "",
        roots=(),
        exists=lambda path: True,
    )
    assert found == "/usr/bin/code"


def test_the_standard_install_roots_answer_last() -> None:
    found = quick_lookup(
        "chrome",
        app_paths=lambda name: "",
        which=lambda name: "",
        roots=(r"C:\Program Files\Google\Chrome\Application",),
        exists=lambda path: path.endswith("chrome.exe"),
    )
    assert found.endswith("chrome.exe")


def test_a_name_that_resolves_to_nothing_is_empty() -> None:
    assert (
        quick_lookup("mystery", app_paths=lambda name: "", which=lambda name: "", roots=(), exists=lambda path: False)
        == ""
    )


def test_a_path_is_not_a_name() -> None:
    """A path is the caller's business; this answers only what it can vouch for."""
    assert quick_lookup("../evil", app_paths=lambda name: "x", which=lambda name: "x", roots=("r",), exists=lambda p: True) == ""
    assert quick_lookup(r"C:\Windows\notepad.exe", app_paths=lambda name: "x", which=lambda name: "x") == ""


def asked_for(line: str, known: str = "") -> list[str]:
    """The sentences this line is asked about, with the index-free lookup stubbed."""
    gate = SafetyGate(decider=None, live=True)
    said: list[str] = []

    async def hook(cmd: Any, verdict: Any) -> bool:
        said.append(verdict.reason)
        gate.confirm_how = "terminal"
        return True

    gate.confirm = hook
    original = opening.quick_name

    def fake(phrase: str) -> str:
        return known

    opening.quick_name = fake  # type: ignore[assignment]
    try:
        cmd = parse_line(line)
        assert isinstance(cmd, Command), line
        asyncio.run(gate.check(cmd, Frame(jpeg=JPEG, width=320, height=200, t=0.0), targets=[]))
    finally:
        opening.quick_name = original  # type: ignore[assignment]
    return said


def test_a_well_known_name_opens_without_asking() -> None:
    assert asked_for('open "Notepad"', known=r"C:\Windows\notepad.exe") == [], (
        "a name Windows itself can resolve was asked about, which a client with no "
        "confirmation window cannot answer"
    )


def test_a_name_that_resolves_to_nothing_still_asks() -> None:
    said = asked_for('open "mystery"', known="")
    assert len(said) == 1
    assert "nothing here can say what" in said[0]


@pytest.mark.skipif(not hasattr(opening, "quick_name"), reason="the index-free lookup is the subject")
def test_the_lookup_is_what_the_gate_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mutation: drop the `opening.quick_name` call in `_open_verdict` and this reads 1."""
    monkeypatch.setattr(opening, "quick_name", lambda phrase: "/opt/notepad")
    said = asked_for('open "Notepad"', known="/opt/notepad")
    assert said == []
