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
