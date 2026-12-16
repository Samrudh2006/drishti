"""What a person reads when the gate asks, and when they say no."""

import asyncio

import pytest

from drishti.engine.commands import parse_line
from drishti.engine.safety import SafetyGate


class Stub:
    async def decide(self, questions, text=None):  # noqa: ANN001, ANN201
        return []


def _denied(line: str) -> object:
    async def never(cmd, verdict):  # noqa: ANN001, ANN202
        return False

    built = SafetyGate(Stub(), platform="windows", confirmations=True, live=True, confirm=never)
    parsed = parse_line(line)
    assert not isinstance(parsed, str), (line, parsed)
    return asyncio.run(built.check(parsed))


def _allowed(line: str) -> object:
    async def always(cmd, verdict):  # noqa: ANN001, ANN202
        return True

    built = SafetyGate(Stub(), platform="windows", confirmations=True, live=True, confirm=always)
    parsed = parse_line(line)
    assert not isinstance(parsed, str), (line, parsed)
    return asyncio.run(built.check(parsed))


@pytest.mark.parametrize("line", ["press control+return", "press shift+forwarddelete"])
def test_a_refusal_says_nothing_was_done(line: str) -> None:
    result = _denied(line)
    assert result.action == "deny", result
    assert result.reason.endswith("you did not confirm it, so nothing was done"), result.reason
    assert "not confirmed)" not in result.reason, result.reason


@pytest.mark.parametrize("line", ["press control+return"])
def test_an_approval_says_so(line: str) -> None:
    result = _allowed(line)
    assert result.action == "allow", result
    assert result.reason.endswith("you confirmed it"), result.reason


def test_a_sentence_can_be_reworded_without_changing_the_branch() -> None:
    """The point of the code: gatewire and dispatch branch on it, not on the words."""
    from drishti.engine.safety import FOCUS, TARGET, Verdict, target_of

    reworded_focus = Verdict("confirm", "I cannot tell which field this goes into", code=FOCUS)
    assert target_of(reworded_focus) == "I cannot tell which field this goes into"

    reworded_target = Verdict("confirm", "target is button OK", code=TARGET)
    assert target_of(reworded_target) == "button OK"

    # No code means no target, whatever the sentence says, so an old sentence cannot
    # reach this branch by accident.
    assert target_of(Verdict("confirm", "target is button OK")) == ""


def test_a_confirm_says_what_it_does_not_our_arithmetic() -> None:
    """The sentence the parent decided on, pinned exactly, with the score kept."""
    from drishti.decide.base import Answer

    class High:
        async def decide(self, questions, *, text="", images=(), state=None):  # noqa: ANN001, ANN201
            return [Answer(name=q.name, kind="score", score=4.0) for q in questions]

    built = SafetyGate(High(), platform="windows", confirmations=True, levels=5, threshold=0.6)
    # A click at coordinates names its own target, so the unknown-focus floor does not
    # fire and the score is what decides.
    parsed = parse_line("click 100 100")
    assert not isinstance(parsed, str)
    verdict = asyncio.run(built.assess(parsed))
    assert verdict.action == "confirm", verdict
    assert verdict.reason == "this can change something that is hard to undo, so I am asking first", verdict.reason
    assert ">=" not in verdict.reason
    assert verdict.risk is not None, "the score has to survive on the verdict"
