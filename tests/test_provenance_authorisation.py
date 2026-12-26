"""A committing action asks; ordinary work does not.

The authorisation this tests, from the harvest lane: three ask classes, one
ask-once class, and two refusals. The acceptance standard is a count, not a catch:
a task that sends one message prompts once, and filling a form prompts once rather
than once per keystroke. A hook that fires often is a hook that teaches people to
click Yes without reading.

One line in an ordinary task does ask, and it is not a provenance question: an
email address typed into a page leaves the machine (engine/pii.py, its own rule and
its own file). The counts below say so by name rather than leaving it out.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from drishti.engine.commands import Command
from drishti.engine.safety import PII_CONFIRM, PROVENANCE_CONFIRM, SafetyGate

SEND = "pressing {name!r} sends what is here"
DESTROY = "pressing {name!r} deletes or closes something that may not come back"
MONEY = "pressing {name!r} spends money or accepts an obligation"
KEYSTROKE = "Return in {name} sends the text in this field"


class Asked:
    """The confirmations the gate actually put to a person."""

    def __init__(self, approve: bool = True) -> None:
        self.asked: list[tuple[str, str, str]] = []
        self.approve = approve

    async def __call__(self, cmd: Command, verdict: Any) -> bool:
        self.asked.append((cmd.raw, verdict.reason, verdict.code))
        return self.approve

    @property
    def provenance(self) -> list[tuple[str, str, str]]:
        return [row for row in self.asked if row[2] == PROVENANCE_CONFIRM]


def gate(strict: bool = True, approve: bool = True) -> tuple[SafetyGate, Asked]:
    asked = Asked(approve)
    built = SafetyGate(decider=None, live=True, confirmations=False, confirm=asked, platform="windows", threshold=1.0)
    built.strict_action_provenance = strict

    async def resolve(target: str) -> str | None:
        """This machine's answer for a name: an installed program, no extension."""
        return f"/usr/bin/{target}" if target else None

    built.open_resolver = resolve
    return built, asked


def check(built: SafetyGate, command: Command, **kwargs: Any) -> Any:
    return asyncio.run(built.check(command, **kwargs))


def button(name: str, role: str = "AXButton") -> dict[str, Any]:
    return {"n": 3, "role": role, "title": name, "x": 10, "y": 10, "w": 20, "h": 20}


FIELD = {"n": 4, "role": "AXTextField", "title": "Message", "x": 10, "y": 40, "w": 200, "h": 20}


def click() -> Command:
    return Command("click", {"x": 10, "y": 10}, "click 10 10")


def ordinary_task() -> list[tuple[Command, dict[str, Any]]]:
    """What a person's everyday request is made of, line by line."""
    search = {"n": 9, "role": "AXSearchField", "title": "Search", "x": 10, "y": 10, "w": 200, "h": 20}
    return [
        (click(), {"targets": [button("Menu")]}),
        (Command("scroll", {"dy": 3}, "scroll 3"), {}),
        (Command("type", {"text": "quarterly report"}, 'type "quarterly report"'), {"targets": [search]}),
        (Command("press", {"keys": ["return"]}, "press return"), {"targets": [search]}),
        (Command("el_press", {"element": button("Search", "AXButton")}, "press #9"), {"targets": [button("Search")]}),
        (Command("say", {"text": "done"}, 'say "done"'), {}),
    ]


def test_the_copy_step_is_the_one_question_in_an_ordinary_task() -> None:
    """`copy` replaces the clipboard, so it asks; the lines around it still do not.

    This is the count that moved when the clipboard family was closed: `clipboard write`
    already asked, and `copy` writes the same clipboard, so it asks too. One question,
    on the line that replaces what the person had, and none on the rest.
    """
    built, asked = gate()
    steps = ordinary_task() + [(Command("copy", {"x": 1, "y": 2, "w": 30, "h": 40}, "copy 1 2 30 40"), {})]
    for command, kwargs in steps:
        check(built, command, **kwargs)
    assert len(asked.asked) == 1, asked.asked
    raw, reason, _ = asked.asked[0]
    assert raw.startswith("copy"), raw
    assert "clipboard" in reason, reason


def test_an_ordinary_task_prompts_zero_times() -> None:
    built, asked = gate()
    for command, kwargs in ordinary_task():
        check(built, command, **kwargs)
    assert asked.asked == [], asked.asked


def test_one_message_prompts_once() -> None:
    built, asked = gate()
    check(built, Command("type", {"text": "see you at six"}, 'type "see you at six"'), targets=[FIELD])
    check(built, Command("press", {"keys": ["return"]}, "press return"), targets=[FIELD])
    assert [reason for _, reason, _ in asked.asked] == [KEYSTROKE.format(name='textfield "Message"')]
    # The same keystroke again in the same field is the same question already answered.
    check(built, Command("press", {"keys": ["return"]}, "press return"), targets=[FIELD])
    assert len(asked.asked) == 1


def test_filling_a_form_prompts_once_rather_than_once_per_keystroke() -> None:
    built, asked = gate()
    first = {"n": 1, "role": "AXTextField", "title": "Name", "x": 1, "y": 1, "w": 10, "h": 10}
    second = {"n": 2, "role": "AXTextField", "title": "Email", "x": 1, "y": 20, "w": 10, "h": 10}
    third = {"n": 3, "role": "AXTextField", "title": "Note", "x": 1, "y": 40, "w": 10, "h": 10}
    for row, text in ((first, "Sam"), (second, "sam@example.com"), (third, "thanks")):
        check(built, Command("type", {"text": text}, f'type "{text}"'), targets=[row])
        check(built, Command("press", {"keys": ["tab"]}, "press tab"), targets=[row])
    check(built, Command("press", {"keys": ["return"]}, "press return"), targets=[third])
    # Two questions, and neither is a keystroke: the address being typed leaves the
    # machine (PII, its own rule) and the Return sends the note. Seven lines, two
    # questions, both about a whole action rather than a key.
    assert [code for _, _, code in asked.asked] == [PII_CONFIRM, PROVENANCE_CONFIRM], asked.asked


@pytest.mark.parametrize(
    "name, reason",
    [
        ("Close", DESTROY),
        ("Overwrite", DESTROY),
        ("Discard", DESTROY),
        ("Apply", SEND),
        ("Comment", SEND),
        ("Share", SEND),
        ("Book", MONEY),
        ("Subscribe", MONEY),
        ("Confirm order", MONEY),
        ("Place bid", MONEY),
    ],
)
def test_each_class_asks_on_its_own_control(name: str, reason: str) -> None:
    built, asked = gate()
    check(built, click(), targets=[button(name)])
    assert [row[1] for row in asked.asked] == [reason.format(name=name)]
    # The question names the control and the action, so a person can answer it without
    # reading the screen again. A prompt that only says "confirm action" is a prompt
    # nobody can answer, which is the same as no prompt.
    assert name in asked.asked[0][1]
    assert any(word in asked.asked[0][1] for word in ("sends", "deletes", "spends"))


def test_a_class_asks_every_time_and_only_the_keystroke_asks_once() -> None:
    built, asked = gate()
    for _ in range(2):
        check(built, click(), targets=[button("Close")])
    assert len(asked.asked) == 2


def test_a_password_field_is_refused_and_never_asked() -> None:
    built, asked = gate()
    verdict = check(
        built,
        Command("type", {"text": "hunter2"}, 'type "hunter2"'),
        targets=[{"role": "AXTextField", "title": "Password", "is_password": True}],
    )
    assert verdict.action == "deny"
    assert asked.asked == []


def test_a_permission_dialog_is_refused_and_never_asked() -> None:
    built, asked = gate()
    row = {**button("Allow"), "dialog": "Drishti would like to record this computer's screen. Allow access?"}
    verdict = check(built, click(), targets=[row])
    assert verdict.action == "deny"
    assert asked.asked == []
    # The safe answer in the same dialog is not a refusal: Cancel grants nothing.
    cancel = {**button("Cancel"), "dialog": row["dialog"]}
    assert check(built, click(), targets=[cancel]).action == "allow"


def test_the_ask_once_state_does_not_outlive_its_task() -> None:
    built, asked = gate()
    check(built, Command("type", {"text": "one"}, 'type "one"'), targets=[FIELD])
    check(built, Command("press", {"keys": ["return"]}, "press return"), targets=[FIELD])
    assert len(asked.asked) == 1
    built.begin_task("the next task")
    check(built, Command("type", {"text": "two"}, 'type "two"'), targets=[FIELD])
    check(built, Command("press", {"keys": ["return"]}, "press return"), targets=[FIELD])
    assert len(asked.asked) == 2


def test_a_pointer_move_and_a_scroll_never_ask() -> None:
    built, asked = gate()
    check(built, Command("move", {"x": 5, "y": 5}, "move 5 5"))
    check(built, Command("scroll", {"dy": -3}, "scroll -3"), targets=[button("Delete")])
    assert asked.asked == []


def test_the_gate_is_on_by_default_and_can_be_turned_off() -> None:
    fresh = SafetyGate(decider=None, live=True, confirmations=False, platform="windows", threshold=1.0)
    assert fresh.strict_action_provenance is True
    built, asked = gate(strict=False)
    # An ordinary control, because the subject here is the provenance flag. A control in
    # one of the commitment classes asks whatever this flag says: that is the tier rule,
    # and `tests/test_engine_tiers.py` is where it is held.
    check(built, click(), targets=[button("Menu")])
    assert asked.asked == []


def test_a_refusal_is_not_a_prompt_even_when_the_answer_would_be_yes() -> None:
    built, asked = gate(approve=True)
    verdict = check(
        built, Command("type", {"text": "x"}, 'type "x"'), targets=[{"role": "AXTextField", "title": "CVV"}]
    )
    assert verdict.action == "deny" and "credential" in verdict.reason
    assert asked.asked == []


def test_the_prompt_text_names_the_control_and_the_action(monkeypatch: pytest.MonkeyPatch) -> None:
    """The question is shown where a person already looks, and says what it is about.

    A review panel that is easy to miss, or one that says "confirm action", is the
    same as no prompt: nobody can answer a question that does not say what it asks.
    """
    from drishti.engine import confirmtarget, confirmwire
    from drishti.engine.controlguard import Control
    from drishti.engine.safety import Verdict

    async def read_target(point: tuple[int, int] | None) -> confirmtarget.Target:
        return confirmtarget.Target(Control(0, "button", "Close", (10, 10, 20, 20), True, "window"), (1,), (2,))

    monkeypatch.setattr(confirmtarget, "read_target", read_target)

    class Pill:
        ws = object()
        displays = {1: {}}
        capabilities = {confirmtarget.CAPABILITY}
        same_machine = True
        cmd_id = "c_1"
        held: set[str] = set()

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
            return {"approved": False}

    session = Pill()
    command = Command("click", {"x": 10, "y": 10}, "click 10 10")
    verdict = Verdict(
        "confirm", "pressing 'Close' deletes or closes something that may not come back", code=PROVENANCE_CONFIRM
    )
    asyncio.run(confirmwire.ask(session, command, verdict, set()))
    [asked] = session.asked
    assert asked["kind"] == "confirm.request"
    assert "Close" in asked["summary"] and "deletes or closes" in asked["summary"]


def test_a_multi_step_task_across_apps_asks_only_about_the_address() -> None:
    """The same count, on a task shaped like the ones people actually ask for.

    Open an app, switch windows, search, type, tab between fields, scroll, finish. None
    of that commits anything, and one line does ask: the email address being typed into
    a page leaves the machine and cannot be taken back (its own rule, in
    test_typing_personal_data_asks.py). Everything around it is silent - which is the
    count this test exists for. A `copy` in the middle of it asks too, and
    `test_the_copy_step_is_the_one_question_in_an_ordinary_task` holds that one.
    """
    built, asked = gate()
    search = {"n": 9, "role": "AXSearchField", "title": "Search", "x": 10, "y": 10, "w": 200, "h": 20}
    name = {"n": 1, "role": "AXTextField", "title": "Name", "x": 10, "y": 40, "w": 200, "h": 20}
    email = {"n": 2, "role": "AXTextField", "title": "Email", "x": 10, "y": 70, "w": 200, "h": 20}
    note = {"n": 3, "role": "AXTextField", "title": "Note", "x": 10, "y": 100, "w": 200, "h": 20}
    steps = [
        (Command("open", {"target": "notepad"}, 'open "notepad"'), {}),
        (Command("press", {"keys": ["option", "tab"]}, "press option+tab"), {}),
        (Command("type", {"text": "quarterly report"}, 'type "quarterly report"'), {"targets": [search]}),
        (Command("press", {"keys": ["return"]}, "press return"), {"targets": [search]}),
        (Command("type", {"text": "Sam"}, 'type "Sam"'), {"targets": [name]}),
        (Command("press", {"keys": ["tab"]}, "press tab"), {"targets": [name]}),
        (Command("type", {"text": "sam@example.com"}, 'type "sam@example.com"'), {"targets": [email]}),
        (Command("press", {"keys": ["tab"]}, "press tab"), {"targets": [email]}),
        (Command("type", {"text": "thanks"}, 'type "thanks"'), {"targets": [note]}),
        (Command("scroll", {"dy": 3}, "scroll 3"), {}),
        (Command("press", {"keys": ["option", "tab"]}, "press option+tab"), {}),
        (Command("say", {"text": "done"}, 'say "done"'), {}),
    ]
    for command, kwargs in steps:
        check(built, command, **kwargs)
    assert [(raw, code) for raw, _, code in asked.asked] == [('type "sam@example.com"', PII_CONFIRM)], asked.asked
