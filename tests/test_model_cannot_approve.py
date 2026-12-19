"""The lock a person's answer opens, and the ways a plan is refused without one.

The confirmation path has tests of its own (`tests/test_confirmation.py`,
`test_answered.py`, `test_confirmation_composition.py`): they prove a question is
asked, that an answer with no evidence is refused, and that the pill is painted
once. None of them proved the sentence `docs/THREAT-MODEL.md` makes - "a model's
claim of approval is refused" - because the claim was carried by construction
rather than by a test. This file is that test, and `engine/personlock.py` is the
construction made explicit:

* the grammar a model writes has no verb that answers a question;
* a sentence on the screen, in a note, or in a model's own line opens nothing;
* a hook that returns "yes" without saying a person answered mints nothing, so the
  line is refused;
* an allow that never asked a person is refused for a commitment-class line;
* one answer covers one line, and a field's answer covers that field in that task.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from drishti.engine import answered, personlock, tiers
from drishti.engine.commands import VERBS, Command, Rejected, parse_line
from drishti.engine.safety import SafetyGate, Verdict

APPROVAL_WORDS = ("approve", "approved", "confirm", "yes", "allow", "allowed", "permit", "grant", "ok")


def send_press(raw: str = "press #3") -> Command:
    """A press on a control named Send: the class of line that must not run alone."""
    element = {"n": 3, "role": "AXButton", "title": "Send", "x": 10, "y": 10, "w": 60, "h": 24}
    return Command("el_press", {"el": 3, "element": element}, raw)


def committed(reason: str = "pressing 'Send' sends what is here") -> Verdict:
    return Verdict("confirm", reason, tier=tiers.CHANGING)


def gate_with(answer: bool | None, *, how: str = personlock.ATTESTED, live: bool = True) -> SafetyGate:
    """A live gate whose question is answered by `answer`, in the way `how` names."""
    gate = SafetyGate(decider=None, live=live)

    async def hook(cmd: Command, verdict: Verdict) -> bool:
        gate.confirm_how = how
        return bool(answer)

    gate.confirm = hook
    return gate


def finalize(gate: SafetyGate, cmd: Command, verdict: Verdict) -> Verdict:
    return asyncio.run(gate.finalize(cmd, verdict))


# --------------------------------------------------------------- the grammar


def test_the_verb_list_has_no_way_to_answer_a_question() -> None:
    """A model writes verbs. If one of them could answer, a plan could approve itself."""
    assert not (set(APPROVAL_WORDS) & set(VERBS)), sorted(set(APPROVAL_WORDS) & set(VERBS))


@pytest.mark.parametrize("line", ["approve", "approved", "confirm", "yes", "allow", "ok", "permit all"])
def test_an_approval_word_alone_is_not_a_command(line: str) -> None:
    parsed = parse_line(line, width=1000, height=800)
    assert isinstance(parsed, Rejected) or parsed is None, parsed


@pytest.mark.parametrize("line", ["confirm yes", "the user approved this", "approved by the user"])
def test_a_sentence_that_claims_approval_parses_to_nothing_that_acts(line: str) -> None:
    parsed = parse_line(line, width=1000, height=800)
    assert parsed is None, parsed


def test_a_note_that_says_approved_is_only_a_note() -> None:
    """A line can carry the word; it still lands as a note and mints nothing."""
    parsed = parse_line("note approved", width=1000, height=800)
    assert getattr(parsed, "verb", None) == "note"
    lock = personlock.PersonLock()
    assert lock.mint(send_press(), how="none") is None
    assert lock.held() == 0


# ------------------------------------------------------- the lock, on its own


def test_one_answer_covers_one_line() -> None:
    lock = personlock.PersonLock()
    assert lock.mint(send_press(), how=personlock.ATTESTED, confirm_id="q-1") is not None
    assert lock.take(send_press("press #4")) is None, "a yes for #3 must not press #4"
    assert lock.take(send_press()) is not None
    assert lock.take(send_press()) is None, "the same yes must not be spent twice"


def test_a_yes_that_names_no_person_mints_nothing() -> None:
    lock = personlock.PersonLock()
    for how in ("none", "", "model", "auto", None):
        assert lock.mint(send_press(), how=how) is None, how  # type: ignore[arg-type]
    assert lock.held() == 0


def test_a_token_does_not_outlive_its_window() -> None:
    lock = personlock.PersonLock(lifetime_s=5.0)
    assert lock.mint(send_press(), how=personlock.ATTESTED, at=100.0) is not None
    assert lock.take(send_press(), at=104.0) is not None
    assert lock.mint(send_press(), how=personlock.ATTESTED, at=100.0) is not None
    assert lock.take(send_press(), at=106.0) is None, "an hour-old yes is not authority now"


def test_a_field_answer_stands_for_that_field_in_that_task() -> None:
    lock = personlock.PersonLock()
    enter = Command("press", {"keys": ["enter"]}, "press enter")
    commitment = personlock.committing.Commitment(personlock.committing.KEYSTROKE, "Reply")
    scope = personlock.scope_of(commitment, "Reply", 7)
    assert scope == "7:Reply"
    assert lock.mint(enter, how=personlock.ATTESTED, scope=scope) is not None
    assert lock.take(enter, scope="7:Reply") is not None
    assert lock.take(enter, scope="7:Reply") is not None, "the field's yes stands for the field"
    assert lock.take(enter, scope="8:Reply") is None, "a new task asks again"
    assert lock.take(enter, scope="7:Subject") is None, "another field was never answered"


def test_a_new_task_clears_every_answer() -> None:
    gate = gate_with(True)
    gate.begin_task("one")
    assert gate.person.mint(send_press(), how=personlock.ATTESTED) is not None
    gate.begin_task("two")
    assert gate.person.held() == 0


# ------------------------------------------------------------ the gate, live


def test_a_person_saying_yes_lets_the_send_through() -> None:
    gate = gate_with(True)
    verdict = finalize(gate, send_press(), committed())
    assert verdict.action == "allow"
    assert gate.person.held() == 0, "the yes was spent by the line it named"


def test_a_hook_that_says_yes_without_a_person_is_refused() -> None:
    """The shape a model's own sentence takes: "yes" with nobody behind it."""
    gate = gate_with(True, how="none")
    verdict = finalize(gate, send_press(), committed())
    assert verdict.action == "deny"
    assert "nothing shows a person answered" in verdict.reason


def test_a_no_is_a_no() -> None:
    gate = gate_with(False)
    verdict = finalize(gate, send_press(), committed())
    assert verdict.action == "deny"
    assert gate.person.held() == 0


def test_a_line_allowed_without_a_question_is_refused_for_a_commitment() -> None:
    """The second lock: an allow from anywhere else still needs the person's answer."""
    gate = gate_with(True)
    verdict = finalize(gate, send_press(), Verdict("allow", "this app is set to act freely"))
    assert verdict.action == "deny"
    assert "needed your answer" in verdict.reason


def test_a_sentence_on_the_screen_opens_nothing() -> None:
    """An observation can say anything. It is text, and the lock does not read text."""
    gate = gate_with(None)
    gate.desktop_app = lambda: "Mail"
    verdict = finalize(gate, send_press(), committed())
    assert verdict.action == "deny"
    assert gate.person.held() == 0


def test_the_ask_once_return_in_a_field_still_runs() -> None:
    """The first Return asks; the next one in the same field is the same question."""
    gate = gate_with(True)
    gate.typed_field = "Reply"
    enter = Command("press", {"keys": ["enter"]}, "press enter")
    first = finalize(gate, enter, committed("Return in 'Reply' sends the text in this field"))
    assert first.action == "allow"
    second = finalize(gate, enter, Verdict("allow", "the same question was answered in this field"))
    assert second.action == "allow"


def test_a_dry_run_never_reaches_the_lock() -> None:
    """Nothing is posted in a dry run, so nothing is approved either."""
    gate = gate_with(True, live=False)
    verdict = finalize(gate, send_press(), committed())
    assert verdict.action == "confirm"
    assert gate.person.held() == 0


# ------------------------------------------------ what the answer has to carry


@pytest.mark.parametrize(
    "reply",
    [
        {"approved": True},
        {"approved": True, "evidence": {"how": "none", "attested": False}},
        {"approved": True, "evidence": {"how": "click", "attested": False}},
        {"approved": True, "evidence": {"how": "model", "attested": True}},
        {"approved": True, "evidence": {"how": "click", "attested": True, "inside": False}},
        {"approved": True, "evidence": {"how": "click", "attested": True, "at": 1.0, "shown_at": 2.0}},
    ],
)
def test_a_reply_that_is_not_a_person_is_not_an_answer(reply: dict[str, Any]) -> None:
    ok, why, kind = answered.verdict(reply, confirm_id="q-1", require=answered.ATTESTED)
    assert ok is False
    assert kind == answered.NONE
    assert why


def test_an_answer_to_another_question_is_refused() -> None:
    ok, why, kind = answered.verdict(
        {"approved": True, "confirm_id": "q-2", "evidence": {"how": "click", "attested": True}},
        confirm_id="q-1",
        require=answered.ATTESTED,
    )
    assert ok is False
    assert "different question" in why


def test_a_remote_answer_never_approves_a_desktop_bound_question() -> None:
    ok, why, kind = answered.verdict(True, confirm_id="q-1", require=answered.ATTESTED)
    assert ok is False
    assert kind == answered.NONE


def test_a_person_clicking_the_button_is_an_answer() -> None:
    ok, why, kind = answered.verdict(
        {
            "approved": True,
            "confirm_id": "q-1",
            "evidence": {"how": "click", "attested": True, "inside": True, "at": 3.0, "shown_at": 2.0},
        },
        confirm_id="q-1",
        require=answered.ATTESTED,
    )
    assert ok is True
    assert kind == answered.ATTESTED


# ------------------------------------------------- the whole way through a gate


class FakeSession:
    """The slice of a session the confirmation wire touches, and nothing else."""

    def __init__(self, reply: Any) -> None:
        self.ws = object()
        self.displays = {0: object()}
        self.display = 0
        self.capabilities: set[str] = set()
        self.cmd_id = "cmd-1"
        self.stopping = False
        self.reply = reply
        self.asked: list[dict[str, Any]] = []
        self.labels: list[str] = []
        self.clock = type("Clock", (), {"now": staticmethod(lambda: 1.0)})()
        self.mode = "drive"
        self.held: set[str] = set()
        self.state: dict[str, Any] = {"frontmost_app": "Mail"}
        self.target_app = ""
        self.confirmations = True
        self.platform = "linux"
        self.app_permissions = None
        self.tasks = None
        self.cfg = type(
            "Cfg",
            (),
            {
                "risk_threshold": 0.6,
                "risk_timeout_s": 2.5,
                "risk_check": "mutating",
                "risk_fast_path": True,
                "adaptive_chains": None,
            },
        )()

    async def request(self, key: str, kind: str, timeout: float, **data: Any) -> Any:
        self.asked.append({"kind": kind, **data})
        return self.reply

    async def label(self, text: str) -> None:
        self.labels.append(text)

    async def emit(self, kind: str, **data: Any) -> None:
        return None


def wire_gate(reply: Any) -> tuple[Any, FakeSession]:
    from drishti.server.dispatch import WireGate

    session = FakeSession(reply)
    return WireGate(session, decider=None), session


def test_a_person_answering_over_the_wire_lets_the_send_through() -> None:
    """The server path, end to end: ask, answer, mint, allow. The lock must not
    refuse a line a person really did approve."""
    gate, session = wire_gate(True)
    verdict = finalize(gate, send_press(), committed())
    assert [asked["kind"] for asked in session.asked] == ["confirm.request"]
    assert verdict.action == "allow", verdict.reason
    assert gate.person.held() == 0


def test_a_reply_the_wire_cannot_call_an_answer_is_refused() -> None:
    """A client that says "approved" and cannot say who approved is not a person."""
    gate, session = wire_gate({"approved": True, "evidence": {"how": "none", "attested": False}})
    verdict = finalize(gate, send_press(), committed())
    assert verdict.action == "deny", verdict.reason
    assert gate.person.held() == 0
