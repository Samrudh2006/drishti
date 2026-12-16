"""What a saved routine may contain, pinned before it moves into our tree.

A routine is a task the agent re-runs later: it records what the user asked for,
which named elements were pressed, and the word they searched for - and never a
raw coordinate, a key sequence or a typed secret. The rules that keep that true
are what these tests pin.

The module is named once, so pointing ROUTINES at our module runs the same tests.
"""

from __future__ import annotations

import importlib
import os
from typing import Any

import pytest

from drishti.engine.commands import Command, parse_line
from drishti.elements import parse_table

ROUTINES = os.environ.get("DRISHTI_ROUTINES_MODULE", "drishti.engine.routines")


def mod() -> Any:
    return importlib.import_module(ROUTINES)


def el(n: int, role: str = "AXButton", title: str = "Send", x: int = 0, y: int = 0, **rest: Any) -> dict:
    return dict(n=n, role=role, x=x, y=y, w=10, h=10, title=title, **rest)


def table(elements: list[dict] | None = None, width: int = 200, height: int = 100, truncated: bool = False) -> Any:
    data = {
        "table": "t1",
        "frame_seq": 1,
        "frame": [width, height],
        "elements": elements or [el(1)],
        "truncated": truncated,
    }
    return parse_table(data)


def command(verb: str, **args: Any) -> Command:
    return Command(verb=verb, args=args, raw=f"{verb} {args}")


# -------------------------------------------------------------- what may be saved


def test_a_public_line_is_printable_text_of_a_sane_length() -> None:
    public = mod()._public_line
    assert public("search for shoes", 512) is True
    assert public("", 512) is False
    assert public("   ", 512) is False
    assert public("x" * 513, 512) is False
    assert public(None, 512) is False
    assert public(7, 512) is False


def test_a_line_with_a_secret_in_it_is_not_public() -> None:
    assert mod()._public_line("my key is sk-proj-abcdefghijklmnop", 512) is False


def test_a_line_that_is_not_printable_is_not_public() -> None:
    assert mod()._public_line("tab\there", 512) is False


def test_a_search_field_is_a_search_field_by_role_or_by_name() -> None:
    search = mod()._search_field
    assert search({"role": "AXSearchField", "title": "anything"}) is True
    assert search({"role": "AXTextField", "title": "Search the web"}) is True
    assert search({"role": "AXTextField", "title": "Email"}) is False


def test_a_credential_looking_field_is_not_a_search_field() -> None:
    assert mod()._search_field({"role": "AXTextField", "title": "Search password"}) is False


def test_a_routine_word_is_the_users_own_plain_word() -> None:
    word = mod()._word
    assert word("find red shoes", 2) == "red"
    for bad in (0, 4, None, "2"):
        with pytest.raises(ValueError):
            word("find red shoes", bad)
    with pytest.raises(ValueError):
        word("find sk-proj-abcdefghijklmnop", 2), "a key is not a plain word"


def test_a_goal_needs_a_public_request_and_target() -> None:
    valid = mod()._valid_goal
    assert valid("search for shoes", "the browser") is True
    assert valid("x" * 600, "the browser") is False
    assert valid("search for shoes", "x" * 300) is False


def test_a_goal_that_mentions_a_credential_is_not_kept() -> None:
    assert mod()._valid_goal("type my password into the box", "the browser") is False


# ------------------------------------------------------------------ the steps


def test_a_plan_step_carries_only_its_action() -> None:
    step = mod().Step("plan")
    assert step.payload() == {"action": "plan"}


def test_a_press_step_carries_role_and_label_and_keeps_a_word_out() -> None:
    step = mod().Step("press", "AXButton", "Send")
    assert step.payload() == {"action": "press", "role": "AXButton", "label": "Send"}


def test_a_type_step_carries_the_word_number() -> None:
    assert mod().Step("type", "AXSearchField", "Search", 2).payload() == {
        "action": "type",
        "role": "AXSearchField",
        "label": "Search",
        "word": 2,
    }


def test_a_plan_payload_reads_back_as_a_plan_step() -> None:
    step = mod().Step.read({"action": "plan"}, "find shoes")
    assert (step.action, step.role, step.label, step.word) == ("plan", "", "", None)


@pytest.mark.parametrize(
    "bad",
    [
        {"action": "delete", "role": "AXButton", "label": "Send"},
        {"action": "press", "role": "AXWindow", "label": "Send"},
        {"action": "press", "role": "AXButton", "label": ""},
        {"action": "press", "role": "AXButton", "label": "x" * 201},
        {"action": "press", "role": "AXButton", "label": "Send", "word": 1},
        {"action": "press", "role": "AXButton", "label": "Send", "extra": 1},
        "not a dict",
    ],
)
def test_an_unexpected_step_payload_is_refused(bad: Any) -> None:
    with pytest.raises(ValueError):
        mod().Step.read(bad, "find shoes")


def test_a_type_step_must_name_a_search_field() -> None:
    with pytest.raises(ValueError):
        mod().Step.read({"action": "type", "role": "AXTextField", "label": "Email", "word": 1}, "find shoes")


def test_a_type_step_must_carry_a_word_the_user_said() -> None:
    with pytest.raises(ValueError):
        mod().Step.read({"action": "type", "role": "AXSearchField", "label": "Search", "word": 9}, "find shoes")


def test_a_step_resolves_to_an_element_command_for_one_matching_element() -> None:
    step = mod().Step("press", "AXButton", "Send")
    cmd = step.resolve(table(), "find shoes")
    assert isinstance(cmd, Command)
    assert cmd.verb == "el_press" and cmd.args["el"] == 1


def test_a_step_does_not_resolve_when_the_table_was_truncated() -> None:
    assert mod().Step("press", "AXButton", "Send").resolve(table(truncated=True), "find shoes") is None


def test_a_step_does_not_resolve_when_the_element_is_gone_or_ambiguous() -> None:
    step = mod().Step("press", "AXButton", "Send")
    assert step.resolve(table(elements=[el(1, title="Cancel")]), "find shoes") is None
    assert step.resolve(table(elements=[el(1), el(2, x=20)]), "find shoes") is None


def test_a_step_does_not_resolve_a_disabled_or_dialog_element() -> None:
    step = mod().Step("press", "AXButton", "Send")
    assert step.resolve(table(elements=[el(1, enabled=False)]), "find shoes") is None
    assert step.resolve(table(elements=[el(1, dialog="Delete Report 12?")]), "find shoes") is None


def test_a_plan_step_never_resolves_to_a_command() -> None:
    assert mod().Step("plan").resolve(table(), "find shoes") is None


def test_a_type_step_resolves_with_the_word_quoted() -> None:
    step = mod().Step("type", "AXSearchField", "Search", 2)
    cmd = step.resolve(table(elements=[el(1, role="AXSearchField", title="Search")]), "find red shoes")
    assert cmd is not None and cmd.verb == "el_type"
    assert cmd.args["text"] == "red"


# ---------------------------------------------------------------- the routine


def test_a_routine_carries_its_goal_and_its_steps() -> None:
    routine = mod().Routine("find red shoes", "the browser", (mod().Step("plan"),))
    assert routine.payload() == {
        "request": "find red shoes",
        "target": "the browser",
        "steps": [{"action": "plan"}],
    }


def test_a_routine_reads_back_from_its_own_payload() -> None:
    read = mod().Routine.read(
        {
            "request": "find red shoes",
            "target": "the browser",
            "steps": [{"action": "press", "role": "AXButton", "label": "Send"}],
        }
    )
    assert read.request == "find red shoes"
    assert read.steps[0].action == "press"


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"request": "x", "target": "y"},
        {"request": "x", "target": "y", "steps": []},
        {"request": "x", "target": "y", "steps": [{"action": "plan"}], "extra": 1},
        {"request": "", "target": "y", "steps": [{"action": "plan"}]},
        {"request": "x", "target": "y", "steps": [{"action": "plan"}] * 41},
    ],
)
def test_a_routine_that_is_not_exactly_right_is_refused(bad: Any) -> None:
    with pytest.raises(ValueError):
        mod().Routine.read(bad)


def test_a_routine_may_hold_forty_steps() -> None:
    read = mod().Routine.read({"request": "x", "target": "y", "steps": [{"action": "plan"}] * 40})
    assert len(read.steps) == 40


# -------------------------------------------------------------- the recording


def test_only_a_mutating_line_is_recorded() -> None:
    rec = mod().Recording("find shoes", "the browser")
    rec.acknowledge(command("say", text="hello"))
    rec.acknowledge(command("note", text="thinking"))
    rec.acknowledge(command("inspect", x=1, y=1))
    assert rec.steps == []


def test_typing_is_never_recorded_as_part_of_a_routine() -> None:
    """Typed text may be a password or a name the user did not mean to keep."""
    rec = mod().Recording("find shoes", "the browser")
    rec.acknowledge(command("type", text="hunter2"))
    assert rec.eligible is False
    assert rec.steps == []


def test_a_dictation_line_makes_the_recording_ineligible() -> None:
    rec = mod().Recording("find shoes", "the browser")
    rec.acknowledge(command("click", x=1, y=1, button="left", count=1, dictation_id="d1"))
    assert rec.eligible is False


def test_a_line_with_no_named_element_becomes_a_plan_step() -> None:
    """A bare coordinate is never reused: the plan is redone instead."""
    rec = mod().Recording("find shoes", "the browser")
    rec.acknowledge(command("click", x=1, y=1, button="left", count=1))
    assert rec.steps[0].action == "plan"


def test_a_click_that_hit_a_named_element_is_recorded_as_a_press() -> None:
    rec = mod().Recording("find shoes", "the browser")
    rec.acknowledge(command("click", x=1, y=1, button="left", count=1), hit=el(3, title="Send"))
    assert rec.steps[0].payload() == {"action": "press", "role": "AXButton", "label": "Send"}


def test_a_right_click_or_a_double_click_is_not_recorded_as_a_press() -> None:
    rec = mod().Recording("find shoes", "the browser")
    rec.acknowledge(command("click", x=1, y=1, button="right", count=1), hit=el(3))
    assert rec.steps[0].action == "plan"


def test_an_element_command_is_recorded_by_its_verb() -> None:
    cmd = parse_line("press #1", width=200, height=100, elements=table())
    rec = mod().Recording("find shoes", "the browser")
    rec.acknowledge(cmd)
    assert rec.steps[0].payload() == {"action": "press", "role": "AXButton", "label": "Send"}


def test_typing_into_a_search_field_records_the_users_word_not_the_typed_text() -> None:
    table_with_search = table(elements=[el(1, role="AXSearchField", title="Search")])
    cmd = parse_line('type #1 "red"', width=200, height=100, elements=table_with_search)
    rec = mod().Recording("find red shoes", "the browser")
    rec.acknowledge(cmd)
    assert rec.steps[0].payload() == {"action": "type", "role": "AXSearchField", "label": "Search", "word": 2}


def test_typing_that_was_not_the_users_word_makes_the_recording_ineligible() -> None:
    table_with_search = table(elements=[el(1, role="AXSearchField", title="Search")])
    cmd = parse_line('type #1 "something else"', width=200, height=100, elements=table_with_search)
    rec = mod().Recording("find red shoes", "the browser")
    rec.acknowledge(cmd)
    assert rec.eligible is False
    assert rec.steps == []


def test_a_dialog_element_makes_the_recording_ineligible_for_that_step() -> None:
    rec = mod().Recording("find shoes", "the browser")
    rec.acknowledge(command("click", x=1, y=1, button="left", count=1), hit=el(3, dialog="Delete Report 12?"))
    assert rec.steps[0].action == "plan", "a dialog's button is never replayed"


def test_a_recording_stops_at_the_step_limit() -> None:
    rec = mod().Recording("find shoes", "the browser")
    for _ in range(mod().MAX_STEPS):
        rec.acknowledge(command("click", x=1, y=1, button="left", count=1), hit=el(3))
    rec.acknowledge(command("click", x=1, y=1, button="left", count=1), hit=el(3))
    assert rec.eligible is False


def test_a_finished_recording_becomes_a_candidate_routine() -> None:
    rec = mod().Recording("find red shoes", "the browser")
    rec.acknowledge(command("click", x=1, y=1, button="left", count=1), hit=el(3, title="Send"))
    routine = rec.candidate("done")
    assert routine is not None
    assert routine.request == "find red shoes"
    assert routine.steps[0].label == "Send"


@pytest.mark.parametrize("status", ["running", "failed", "stopped"])
def test_only_a_done_task_becomes_a_routine(status: str) -> None:
    rec = mod().Recording("find red shoes", "the browser")
    rec.acknowledge(command("click", x=1, y=1, button="left", count=1), hit=el(3))
    assert rec.candidate(status) is None


def test_an_empty_or_ineligible_recording_is_not_a_candidate() -> None:
    empty = mod().Recording("find red shoes", "the browser")
    assert empty.candidate("done") is None
    stopped = mod().Recording("find red shoes", "the browser")
    stopped.acknowledge(command("type", text="x"))
    stopped.acknowledge(command("click", x=1, y=1, button="left", count=1), hit=el(3))
    assert stopped.candidate("done") is None


def test_a_recording_of_a_goal_that_cannot_be_kept_is_not_a_candidate() -> None:
    rec = mod().Recording("type my password into the box", "the browser")
    rec.acknowledge(command("click", x=1, y=1, button="left", count=1), hit=el(3))
    assert rec.candidate("done") is None
