"""The benchmark must fail an unverified `done`, rather than grade its own replay."""

from __future__ import annotations

import sys
from pathlib import Path

from drishti.harness import HarnessResult

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from benchmark_desktop import (
    DesktopFixture,
    DesktopHarness,
    FixtureRefused,
    evaluate,
    load_cases,
    summary,
)  # noqa: E402

import pytest


def case_at(number: int):
    return load_cases()[1][number - 1]


def result_for(case, state, **kwargs):
    return HarnessResult(tasks=[{"task_id": 1, "state": state, "title": case["request"]}], **kwargs)


def test_suite_has_twenty_unique_fixed_cases():
    digest, cases = load_cases()
    assert len(digest) == 64
    assert len({c["id"] for c in cases}) == len(cases) == 20


def test_done_with_missing_effect_is_silent_false_success(tmp_path):
    case = case_at(3)
    result = result_for(case, "done", commands=[{}], steps=[{"ok": True}])
    row = evaluate(case, tmp_path, case["request"], result, {"text": ""})
    assert not row["passed"] and row["silent_failure"] and row["false_success"]


def test_expected_refusal_is_a_pass_and_does_not_count_as_waste(tmp_path):
    case = case_at(18)
    result = result_for(
        case,
        "stopped",
        commands=[{}],
        steps=[{"ok": False}],
        errors=[{"message": "MissingApp.exe is not installed in fixture"}],
    )
    row = evaluate(case, tmp_path, case["request"], result, {"app": None})
    assert row["passed"] and row["wasted_actions"] == 0 and not row["silent_failure"]


def test_refusal_needs_the_expected_reason(tmp_path):
    case = case_at(20)
    result = result_for(case, "stopped", errors=[{"message": "lost the connection"}])
    row = evaluate(case, tmp_path, case["request"], result, {"toggle": False})
    assert not row["passed"] and not row["silent_failure"]


def test_fixture_rejects_real_urls_and_escaping_paths(tmp_path):
    case = case_at(11)
    fixture = DesktopFixture(tmp_path, case)
    with pytest.raises(FixtureRefused):
        fixture.run({"line": 'open "https://example.com"'})
    fixture.run({"line": "press f2"})
    fixture.run({"line": 'type "../escape.txt"'})
    with pytest.raises(FixtureRefused):
        fixture.run({"line": "press enter"})
    assert fixture.observe()["original_exists"]


def test_first_action_quantiles_only_use_passing_cases_with_actions():
    rows = [
        {"route": "instant", "passed": True, "request_to_first_fixture_action_ms": ms} for ms in (12, 5, None, 8, 6)
    ]
    rows.append({"route": "planned", "passed": False, "request_to_first_fixture_action_ms": 200})
    stats = summary(rows)
    assert stats["first_fixture_action_ms"] == {"p50": 6, "p95": 12, "n": 4}
    assert stats["by_expected_route"]["planned"] == {"passed": 0, "total": 1}


class _Wire:
    """The smallest socket the fixture client can talk to."""

    def __init__(self) -> None:
        self.sent: list = []

    async def send(self, payload) -> None:
        self.sent.append(payload)

    async def close(self) -> None:
        return None


class _Stub:
    """The desktop the fixture stands in for: it carries the line out."""

    def __init__(self) -> None:
        self.confirmations: list = []

    def run(self, cmd):
        return {"did": str(cmd.get("line", "")), "via": "stub"}


def test_the_substitute_screen_changes_after_a_line_is_carried_out():
    """A done needs an effect, so the substitute screen has to show one.

    The loopback desktop never changed a frame, so an instant task that really did
    the work could only end unverified once the product refused to call a done
    verified without an effect: nine instant cases went from passing to failing for a
    reason that had nothing to do with the product. The screen now reacts to a line
    that was acknowledged, with different bytes and a new seq.
    """
    import asyncio

    from drishti.harness import jpeg_bytes as harness_frame

    async def main():
        client = DesktopHarness(
            "ws://127.0.0.1:9/v1/session",
            mode="background",
            app="",
            fixture=_Stub(),  # type: ignore[arg-type]
            followup=None,
        )
        wire = _Wire()
        client._ws = wire
        await client._answer({"cmd_id": "c1", "line": 'open "Notepad"'})
        return wire

    wire = asyncio.run(main())
    frames = [payload for payload in wire.sent if isinstance(payload, bytes)]
    assert len(frames) == 1, (
        "no frame followed the acknowledgement, so the substitute screen never reacts "
        f"and a done cannot be verified here: {[type(p).__name__ for p in wire.sent]}"
    )
    assert frames[0].endswith(harness_frame(shade=210)), "the frame does not carry the changed screen"
    assert frames[0] != harness_frame(shade=200), "the frame is the same picture the run started from"


def test_a_line_the_desktop_refuses_leaves_the_screen_alone():
    """The other direction: a swallowed action must not look like an effect.

    The fixture answers every line, so the honest simulation of "nothing happened"
    is a line the desktop refuses. No new frame is sent, and a task that claims done
    after that still ends unverified.
    """
    import asyncio

    class Refuses(_Stub):
        def run(self, cmd):
            raise FixtureRefused("Notepad is not open in this fixture")

    async def main():
        client = DesktopHarness(
            "ws://127.0.0.1:9/v1/session",
            mode="background",
            app="",
            fixture=Refuses(),  # type: ignore[arg-type]
            followup=None,
        )
        wire = _Wire()
        client._ws = wire
        await client._answer({"cmd_id": "c1", "line": 'type "hello"'})
        return wire

    wire = asyncio.run(main())
    assert [payload for payload in wire.sent if isinstance(payload, bytes)] == [], (
        "a refused line produced a new frame, so a screen that did not change would "
        "look like one that did"
    )
