"""What Return does, driven through the loop rather than only through the rule.

The rule in `brain/returnrule.py` is tested on its own. This file is the other half:
a press of return goes through `Brain._dispatch`, and these tests are the ones that fail
if the wiring is missing, wrong, or gated in the wrong direction.

The harness is the parity file's - a scripted provider, a sink that records what reached
the executor, and a real SafetyGate - so these run the same loop the product runs.
"""

from __future__ import annotations

import asyncio
from typing import Any

from drishti.elements import parse_table
from drishti.engine.safety import SafetyGate
from tests.test_engine_vendored_parity import (
    Brain,
    BrainConfig,
    KillSwitch,
    Provider,
    Ring,
    SessionClock,
    Sink,
    TaskStore,
)


def run(
    turns: list[list[str]], task: str, *, table: Any = None, focus: dict[str, Any] | None = None
) -> tuple[str, list[str], list[str]]:
    """One scripted run: its status, the lines that reached the executor, and the
    feedback the loop gave the planner."""
    sink = Sink()
    brain = Brain(
        provider=Provider(turns),
        decider=None,
        ring=Ring(),
        executor=sink,
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(dry_run=False, verify_done=False, max_turns=2, early_done_threshold=None),
        printer=lambda message: None,
    )
    if table is not None:
        brain.elements = _Store(table)
    if focus is not None:
        brain._focus = focus
    result = asyncio.run(brain.run(task))
    return result.status, sink.seen, list(brain.feedback)


class _Store:
    """An element store that hands back the one table it was given."""

    def __init__(self, table: Any) -> None:
        self.table = table

    async def wait_for(self, seq: int, width: int, height: int) -> Any:
        return self.table

    def for_frame(self, width: int, height: int) -> Any:
        return self.table


def table_with(rows: list[dict[str, Any]]) -> Any:
    return parse_table({"table": "chrome-7", "frame_seq": 7, "frame": [320, 200], "elements": rows})


def test_a_combo_box_does_not_submit_on_a_screen_that_also_shows_a_password_field() -> None:
    """A login autocomplete is a combo box too, so there the Return is refused."""
    table = table_with(
        [
            {"n": 1, "role": "AXComboBox", "title": "Search or ask a question", "x": 10, "y": 10, "w": 200, "h": 24},
            {"n": 2, "role": "AXSecureTextField", "title": "Password", "x": 10, "y": 40, "w": 200, "h": 24},
        ]
    )
    _status, seen, feedback = run(
        [["press return", 'done "finished"']],
        task="search the web for flights",
        table=table,
        focus={"role": "AXComboBox"},
    )
    assert not any("press" in line for line in seen), f"a Return went out on a login form: {seen}"
    assert any("could sign in or pay" in line for line in feedback), feedback


def test_the_same_combo_box_submits_where_there_is_no_credential_field() -> None:
    table = table_with(
        [{"n": 1, "role": "AXComboBox", "title": "Search or ask a question", "x": 10, "y": 10, "w": 200, "h": 24}]
    )
    _status, seen, _feedback = run(
        [["press return", 'done "finished"']],
        task="search the web for flights",
        table=table,
        focus={"role": "AXComboBox"},
    )
    assert any("press" in line for line in seen), f"a search box did not submit: {seen}"


def test_an_inferred_return_is_not_sent_when_nothing_can_be_named() -> None:
    _status, seen, feedback = run([["press return", 'done "finished"']], task="search the web for flights")
    assert not any("press" in line for line in seen), f"a guessed Return went out: {seen}"
    assert any("Click the Search or Submit button" in line for line in feedback), feedback


def test_an_explicit_return_is_sent_even_though_nothing_can_be_named() -> None:
    _status, seen, _feedback = run([["press return", 'done "finished"']], task="press return to search for flights")
    assert any("press" in line for line in seen), f"the user asked for Return and it was gated: {seen}"


def test_the_rest_of_the_turn_still_runs() -> None:
    # The gate must not end the task: the lines after the gated one still reach the executor.
    _status, seen, _feedback = run(
        [["press return", 'say "searching"', 'done "finished"']], task="search the web for flights"
    )
    assert any("say" in line for line in seen), seen
