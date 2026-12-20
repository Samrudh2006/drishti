"""One instruction through the session, and the three things it must come back with.

The brain here is a scripted socket, not a real brain: what is proven is the client's
own judgement - that it prints what came back and that it exits non-zero for each of
the three failures with its own code. Whether a real brain returns a transcript and a
count is what the client-exe job is for.
"""

from __future__ import annotations

import socket
from typing import Any

import pytest

from drishti.client import trouble
from drishti.client import __main__ as entry


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def url(port: int) -> str:
    return f"ws://127.0.0.1:{port}/v1/session"


class Brain:
    """A socket that says what the test scripts, then closes."""

    def __init__(self, says: list[str]) -> None:
        self.says = list(says)
        self.sent: list[str] = []

    async def recv(self) -> str:
        return self.says.pop(0) if self.says else ""

    async def send(self, data: str) -> None:
        self.sent.append(data)

    async def close(self) -> None:
        return None


def install(monkeypatch: pytest.MonkeyPatch, says: list[str]) -> Brain:
    import websockets

    brain = Brain(says)

    async def connect(address: str, **kwargs: object) -> Brain:
        return brain

    monkeypatch.setattr(websockets, "connect", connect)
    return brain


CREATED = '{"type": "session.created", "data": {"brain": "ours"}}'


def updated(state: str, elements: Any = None) -> str:
    data: dict[str, Any] = {"title": "type the check line", "state": state}
    if elements is not None:
        data["elements"] = elements
    import json

    return json.dumps({"type": "task.updated", "data": data})


def run_check(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], says: list[str], *extra: str) -> tuple[int, str]:
    install(monkeypatch, says)
    # The check reports what came back over a session; it is not an acting test, and
    # the client's default mode now acts (background), which a machine with no desktop
    # actor refuses. Asked for by name here, so these tests stay about the statuses.
    code = entry.main(
        [
            "--check-instruction",
            "type the check line",
            "--mode",
            "dry-run",
            "--url",
            url(free_port()),
            "--seconds",
            "5",
            *extra,
        ]
    )
    out = capsys.readouterr().out
    return code, out


def test_a_transcript_and_a_count_pass_when_a_line_that_acts_was_carried(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    said = '{"type": "say", "data": {"text": "typed the line"}}'
    typed = '{"type": "computer.commands", "data": {"cmds": [{"cmd_id": "1", "line": "press enter"}]}}'
    code, out = run_check(monkeypatch, capsys, [CREATED, typed, said, updated("done", elements=26)])
    assert code == trouble.EXIT_OK, out
    assert "transcript: typed the line" in out
    assert "elements: 26" in out
    assert "check: pass" in out


def test_no_transcript_is_its_own_status(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run_check(monkeypatch, capsys, [CREATED, updated("done", elements=26)])
    assert code == trouble.EXIT_NO_TRANSCRIPT == 7
    assert "transcript: (none)" in out
    assert "no transcript" in out


def test_zero_elements_is_its_own_status_and_not_a_pass(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    said = '{"type": "say", "data": {"text": "typed the line"}}'
    code, out = run_check(monkeypatch, capsys, [CREATED, said, updated("done", elements=0)])
    assert code == trouble.EXIT_NO_ELEMENTS == 8
    assert "elements: 0" in out


def test_a_count_the_brain_never_sent_is_not_read_as_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    said = '{"type": "say", "data": {"text": "typed the line"}}'
    code, out = run_check(monkeypatch, capsys, [CREATED, said, updated("done")])
    assert code == trouble.EXIT_NO_ELEMENTS
    assert "elements: unknown" in out


def test_a_click_that_never_landed_is_its_own_status(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A pointer that did not move is the failure this code exists for."""
    said = '{"type": "say", "data": {"text": "clicked"}}'
    cmds = '{"type": "computer.commands", "data": {"cmds": [{"cmd_id": "1", "line": "click 640 360"}]}}'
    code, out = run_check(monkeypatch, capsys, [CREATED, cmds, said, updated("done", elements=26)])
    # On Linux there is no pointer to read, so the landing is unknown and the check
    # fails rather than claiming a click it cannot see.
    assert code == trouble.EXIT_CLICK_MISSED == 9, out
    assert "aimed=(640, 360)" in out


def test_an_instruction_that_asks_for_typing_must_carry_a_type_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The failure a transcript alone cannot see.

    A brain that opens the app and then only ever says "Notepad is open" returns a
    transcript and a real element count and no click. Without --require that reads as a
    pass, which is exactly what happened on the runner at 19:00.
    """
    said = '{"type": "say", "data": {"text": "Notepad is open"}}'
    acted = '{"type": "computer.commands", "data": {"cmds": [{"cmd_id": "1", "line": "press enter"}]}}'
    code, out = run_check(
        monkeypatch, capsys, [CREATED, acted, said, updated("done", elements=26)], "--require", "type"
    )
    assert code == trouble.EXIT_NO_ACTION == 10, out
    assert "asked for a 'type' line and none was carried" in out


def test_a_carried_type_line_satisfies_the_requirement(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    said = '{"type": "say", "data": {"text": "typed it"}}'
    cmds = (
        '{"type": "computer.commands", "data": {"cmds": [{"cmd_id": "1", "line": "type \\"drishti check\\""}]}}'
    )
    code, out = run_check(
        monkeypatch, capsys, [CREATED, cmds, said, updated("done", elements=26)], "--require", "type"
    )
    assert code == trouble.EXIT_OK, out
    assert "check: pass" in out


def test_the_pass_line_says_what_was_measured() -> None:
    """`check: pass` alone reads as "the run was verified", and it is not what was checked.

    The pass rests on a transcript, an element count, the pointer reaching each aim and
    any required verb being carried - not on the screen having changed.
    """
    import inspect

    from drishti.client import __main__ as entry

    source = inspect.getsource(entry.check_instruction)
    assert "whether the screen changed is not measured here" in source, (
        "the pass line still claims more than the check measured"
    )
    assert '"check: pass"' not in source, "the bare pass line is still there"


def test_a_refusal_the_brain_named_is_printed_and_is_its_own_status(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The sentence the brain sent is the answer, and it must not be thrown away.

    Measured with a real provider on a real GTK window: the session started, frames
    arrived, the brain asked for screen consent, the headless check could not show the
    question, and the brain answered with "I did not start ...: screen access was not
    approved". The check printed only "transcript: (none)" and exit 7, so the one
    sentence that said what to do never reached the person - and the same shape hid a
    missing key and a busy model.
    """
    refusal = (
        '{"type": "error", "data": {"code": "consent_needed", '
        '"message": "I did not start \\"type the check line\\": screen access was not approved."}}'
    )
    # A brain that refuses still publishes a state; the check reads both, and the
    # refusal is what it must say.
    code, out = run_check(monkeypatch, capsys, [CREATED, refusal, updated("done")])
    assert code == trouble.EXIT_REFUSED == 13, out
    assert "error: consent_needed: I did not start" in out
    assert "screen access was not approved" in out
    assert "the brain refused the instruction" in out


def test_an_error_beside_a_transcript_is_printed_and_does_not_change_the_verdict(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A run that said something and also errored keeps its own statuses; the error is
    still printed, because a person reading the check needs both facts."""
    said = '{"type": "say", "data": {"text": "typed the line"}}'
    acted = '{"type": "computer.commands", "data": {"cmds": [{"cmd_id": "1", "line": "press enter"}]}}'
    refusal = '{"type": "error", "data": {"code": "stuck", "message": "the model did not answer in time"}}'
    code, out = run_check(monkeypatch, capsys, [CREATED, acted, said, refusal, updated("done", elements=26)])
    assert code == trouble.EXIT_OK, out
    assert "error: stuck: the model did not answer in time" in out


def test_a_run_that_carried_no_action_is_not_a_pass(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Measured on the benchmark window: two runs passed with an empty fixture log.

    The run carried `move` lines and no click, so there was nothing in the click list to
    fail on, and the check reported a pass over a window that never saw a press. A run
    in which no line that changes the screen was carried out has no result.
    """
    said = '{"type": "say", "data": {"text": "the screen settled"}}'
    moved = '{"type": "computer.commands", "data": {"cmds": [{"cmd_id": "1", "line": "move 375 367"}]}}'
    code, out = run_check(monkeypatch, capsys, [CREATED, moved, said, updated("done", elements=26)])
    assert code == trouble.EXIT_NO_ACTION == 10, out
    assert "nothing was carried out" in out
    assert "no line that changes the screen ran" in out
