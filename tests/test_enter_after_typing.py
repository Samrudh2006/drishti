"""A Return that commits text the plan just typed is not a press on an unknown target."""

import asyncio

from drishti.engine.safety import SafetyGate
from drishti.engine.commands import parse_line


class Stub:
    """A decider that scores everything at zero: the rules decide, not the score."""

    def __init__(self) -> None:
        self.asked = 0

    async def decide(self, questions, text=None):  # noqa: ANN001, ANN201
        self.asked += 1
        return []


def _gate() -> SafetyGate:
    return SafetyGate(Stub(), platform="windows", confirmations=True)


def _cmd(line: str):  # noqa: ANN202
    parsed = parse_line(line)
    assert not isinstance(parsed, str), (line, parsed)
    return parsed


def test_a_return_after_typing_is_not_refused_for_unknown_focus() -> None:
    built = _gate()
    asyncio.run(built.check(_cmd('type "hello"')))
    result = asyncio.run(built.check(_cmd("press return")))
    assert result.reason != "the focused element is unknown", result


def test_a_return_with_nothing_typed_first_still_asks() -> None:
    built = _gate()
    result = asyncio.run(built.check(_cmd("press return")))
    assert result.action == "confirm", result
    assert result.reason == "the focused element is unknown", result


def test_a_click_in_between_does_not_count_as_typing() -> None:
    built = _gate()
    asyncio.run(built.check(_cmd('type "hello"')))
    asyncio.run(built.check(_cmd("click 100 100")))
    result = asyncio.run(built.check(_cmd("press return")))
    assert result.reason == "the focused element is unknown", result
