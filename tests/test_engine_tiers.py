"""Every line has a tier, and the tier decides what happens before it runs.

The half that matters is the refusal: an app set to read only must be shown to be
unable to act, and a line that spends, sends or deletes must be shown to ask even when
a person has turned confirmations off or set the app to act freely. A test that only
proves the happy path would pass with the tier layer deleted.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from drishti.engine import appperms, tiers
from drishti.engine.commands import Command, parse_line
from drishti.engine.safety import SafetyGate
from drishti.engine.sink import ClientSink


def line(text: str, elements: Any = None) -> Command:
    parsed = parse_line(text, width=1920, height=1080, elements=elements)
    assert isinstance(parsed, Command), (text, parsed)
    return parsed


def button(title: str, role: str = "AXButton", dialog: str | None = None) -> dict[str, Any]:
    row: dict[str, Any] = {"role": role, "title": title, "x": 10, "y": 10, "w": 20, "h": 20, "enabled": True}
    if dialog:
        row["dialog"] = dialog
    return row


def press_on(row: dict[str, Any], text: str = "press #1") -> Command:
    return line(text, {1: row})


class Asked:
    def __init__(self, approve: bool = True) -> None:
        self.asked: list[tuple[str, str, str]] = []
        self.approve = approve

    async def __call__(self, cmd: Command, verdict: Any) -> bool:
        self.asked.append((cmd.raw, verdict.reason, verdict.code))
        return self.approve


def gate(level: str | None = None, app: str = "Notepad", confirmations: bool = True,
         threshold: float = 1.0, confirm: Asked | None = None) -> tuple[SafetyGate, Asked, appperms.AppPermissions]:
    store = appperms.AppPermissions.__new__(appperms.AppPermissions)  # no file: nothing is set
    store.path = SimpleNamespace()
    rows: dict[str, str] = {app: level} if level else {}
    store.rows = lambda: dict(rows)  # type: ignore[method-assign]
    store.level = lambda name: rows.get(str(name), appperms.DEFAULT)  # type: ignore[method-assign]
    asked = confirm or Asked()
    built = SafetyGate(
        decider=None, live=True, confirmations=confirmations, confirm=asked, platform="windows",
        threshold=threshold, permissions=store,
    )
    built.desktop_app = lambda: app
    return built, asked, store


def assess(built: SafetyGate, cmd: Command, **kwargs: Any) -> Any:
    return asyncio.run(built.assess(cmd, **kwargs))


def check(built: SafetyGate, cmd: Command, **kwargs: Any) -> Any:
    return asyncio.run(built.check(cmd, **kwargs))


# -- what each line costs ---------------------------------------------------


@pytest.mark.parametrize("text", [
    'say "here it is"', 'done "opened"', 'note "one step"', 'move 5 5', 'scroll 1 2 0 300',
    "press escape", "press tab", "press control+c",
])
def test_showing_and_moving_is_local(text: str) -> None:
    assert tiers.of(line(text), platform="windows")[0] == tiers.LOCAL


@pytest.mark.parametrize("row", [button("Next"), button("Search", role="AXTextField")])
def test_ordinary_named_work_is_local(row: dict[str, Any]) -> None:
    assert tiers.of(press_on(row), targets=[row], platform="windows")[0] == tiers.LOCAL


def test_typing_into_an_ordinary_field_is_local_and_an_unnamed_one_is_not() -> None:
    named = button("Search", role="AXTextField")
    unnamed = button("", role="AXTextField")
    assert tiers.of(press_on(named, 'type #1 "hello"'), targets=[named], platform="windows")[0] == tiers.LOCAL
    assert tiers.of(press_on(unnamed, 'type #1 "hello"'), targets=[unnamed], platform="windows")[0] == tiers.CHANGING


@pytest.mark.parametrize("row", [button("Send"), button("Delete"), button("Pay"), button("Submit")])
def test_a_control_that_spends_sends_or_deletes_is_irreversible(row: dict[str, Any]) -> None:
    assert tiers.of(press_on(row), targets=[row], platform="windows")[0] == tiers.IRREVERSIBLE


def test_a_risky_dialog_is_irreversible_but_its_cancel_is_not() -> None:
    ok = button("OK", dialog="Delete this file?")
    cancel = button("Cancel", dialog="Delete this file?")
    assert tiers.of(press_on(ok), targets=[ok], platform="windows")[0] == tiers.IRREVERSIBLE
    assert tiers.of(press_on(cancel), targets=[cancel], platform="windows")[0] == tiers.LOCAL


@pytest.mark.parametrize("text", ["press control+return", 'type "line\\nbreak"', 'open "https://example.com"'])
def test_sending_and_opening_a_link_are_not_local(text: str) -> None:
    assert tiers.of(line(text), platform="windows")[0] != tiers.LOCAL


def test_an_unknown_verb_fails_closed() -> None:
    assert tiers.of(Command("teleport", {}, "teleport 1 2"), platform="windows")[0] == tiers.IRREVERSIBLE


# -- the table --------------------------------------------------------------


@pytest.mark.parametrize("tier,verb,level,answer", [
    (tiers.LOCAL, "say", appperms.READ_ONLY, tiers.ALLOW),
    (tiers.LOCAL, "type", appperms.READ_ONLY, tiers.DENY),
    (tiers.CHANGING, "click", appperms.READ_ONLY, tiers.DENY),
    (tiers.IRREVERSIBLE, "el_press", appperms.READ_ONLY, tiers.DENY),
    (tiers.LOCAL, "type", appperms.CONFIRM, tiers.ALLOW),
    (tiers.CHANGING, "click", appperms.CONFIRM, tiers.ALLOW),
    (tiers.IRREVERSIBLE, "el_press", appperms.CONFIRM, tiers.CONFIRM),
    (tiers.LOCAL, "type", appperms.FREE, tiers.ALLOW),
    (tiers.CHANGING, "click", appperms.FREE, tiers.ALLOW),
    (tiers.IRREVERSIBLE, "el_press", appperms.FREE, tiers.CONFIRM),
])
def test_the_table(tier: str, verb: str, level: str, answer: str) -> None:
    assert tiers.before(tier, level, verb) == answer


# -- read only: an app that cannot be acted in ------------------------------


@pytest.mark.parametrize("text,row", [
    ('type #1 "hello"', button("Search", role="AXTextField")),
    ("press #1", button("Next")),
    ('click 10 20', None),
    ('open "Notepad"', None),
    ('press control+s', None),
])
def test_a_read_only_app_refuses_every_acting_line(text: str, row: dict[str, Any] | None) -> None:
    built, asked, _ = gate(level=appperms.READ_ONLY)
    cmd = press_on(row, text) if row is not None else line(text)
    verdict = assess(built, cmd, targets=[row] if row else ())
    assert verdict.action == "deny", (text, verdict)
    assert "read only" in verdict.reason
    assert asked.asked == []  # refused, not put to the person


def test_a_read_only_app_still_shows_and_reads() -> None:
    built, _, _ = gate(level=appperms.READ_ONLY)
    assert assess(built, line('say "it is in the menu"')).action == "allow"
    assert assess(built, line('point 10 20 "here"')).action == "allow"


def test_a_read_only_app_is_the_one_set_and_no_other() -> None:
    """The same line, two apps: the level is the app's own and does not leak."""
    built, _, store = gate(level=appperms.READ_ONLY, app="Notepad")
    field = button("Search", role="AXTextField")
    typed = press_on(field, 'type #1 "hello"')

    built.desktop_app = lambda: "Notepad"
    assert assess(built, typed, targets=[field]).action == "deny"

    built.desktop_app = lambda: "Chrome"
    assert assess(built, typed, targets=[field]).action == "allow"


def test_the_default_app_asks_but_does_not_refuse() -> None:
    built, _, _ = gate(level=None)
    field = button("Search", role="AXTextField")
    assert assess(built, press_on(field, 'type #1 "hello"'), targets=[field]).action == "allow"


# -- irreversible: never waved through --------------------------------------


def test_a_send_asks_even_with_confirmations_off() -> None:
    built, asked, _ = gate(confirmations=False)
    send = button("Send")
    verdict = check(built, press_on(send), targets=[send])
    assert verdict.action == "allow" and verdict.reason.endswith("you confirmed it")  # the person said yes
    assert len(asked.asked) == 1, "an irreversible line must be put to the person"


def test_a_send_asks_even_in_an_app_set_to_act_freely() -> None:
    built, asked, _ = gate(level=appperms.FREE)
    send = button("Send")
    check(built, press_on(send), targets=[send])
    assert len(asked.asked) == 1


def test_the_second_yes_is_not_asked_twice_in_the_same_field() -> None:
    built, asked, _ = gate()
    field = button("Message", role="AXTextField")
    check(built, press_on(field, 'type #1 "see you at six"'), targets=[field])
    check(built, line("press return"), targets=[field])
    check(built, line("press return"), targets=[field])
    assert len(asked.asked) == 1


# -- free: ordinary work without the soft questions --------------------------


def test_free_skips_the_unknown_focus_question_and_confirm_does_not() -> None:
    ret = line("press return")
    strict, strict_asked, _ = gate(level=appperms.CONFIRM, confirm=Asked(approve=False))
    assert check(strict, ret).action == "deny"
    assert len(strict_asked.asked) == 1
    loose, loose_asked, _ = gate(level=appperms.FREE)
    assert check(loose, ret).action == "allow"
    assert loose_asked.asked == []


def test_free_does_not_skip_a_target_that_says_delete() -> None:
    built, _, _ = gate(level=appperms.FREE)
    row = button("Delete")
    assert assess(built, press_on(row), targets=[row]).action == "confirm"


# -- the sink holds the same line -------------------------------------------


def sink_session(level: str | None, app: str = "Notepad", approved: Any = None) -> Any:
    store = SimpleNamespace(level=lambda name: level or appperms.DEFAULT)
    return SimpleNamespace(
        clock=SimpleNamespace(now=lambda: 0.0),
        pending_plan=None,
        plan_refusals=[],
        line_task=None,
        scripted_ok=lambda mode: True,
        mode="background",
        local=False,
        state={"frontmost_app": app},
        target_app=None,
        platform="windows",
        app_permissions=store,
        approved_plan=approved,
        posted_lines=[],
    )


def test_the_sink_refuses_a_read_only_apps_line_before_it_reaches_the_client() -> None:
    sink = ClientSink(sink_session(appperms.READ_ONLY))
    out = asyncio.run(sink.execute(line('type "hello"'), None))
    assert out.error and out.error.startswith("app_read_only")


def test_the_sink_lets_an_ordinary_line_through_when_nothing_forbids_it() -> None:
    sink = ClientSink(sink_session(None))
    assert sink._tier_refusal(line('type "hello"')) == ""
