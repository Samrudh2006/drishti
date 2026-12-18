"""What the client does with each message the brain sends.

`Client._handle` is the client's half of the protocol: a line to carry out, a
confirmation to answer, words to show, a task that changed, a plan, an error.
Each case feeds one message through the real dispatcher and reads the report
the client would have printed - and the acknowledgement it sent back, because a
line the brain never hears about is a task that waits forever.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from drishti.client.app import Client
from drishti.client.dispatch import Dispatcher


class Ws:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, payload: str) -> None:
        self.sent.append(json.loads(payload))

    def of_kind(self, kind: str) -> list[dict[str, Any]]:
        return [m for m in self.sent if m.get("type") == kind]


def client(**kwargs: Any) -> Client:
    made = Client("ws://127.0.0.1:1/v1/session", dispatcher=Dispatcher(mode="dry-run"), **kwargs)
    made._ws = Ws()
    return made


def handle(c: Client, kind: str, data: Any) -> None:
    asyncio.run(c._handle({"type": kind, "data": data}))


def test_a_line_is_carried_out_and_acknowledged_by_name() -> None:
    c = client()
    handle(c, "computer.commands", {"cmds": [{"line": "click 10 10", "cmd_id": "c1"}]})
    assert c.report.commands and c.report.commands[0]["ok"] is True
    assert c.report.commands[0]["line"] == "click 10 10"
    results = c._ws.of_kind("computer.command.results")
    assert results and results[0]["data"]["results"][0]["cmd_id"] == "c1"


def test_a_line_that_could_not_run_comes_back_with_its_reason() -> None:
    """The brain has to hear the failure: an ack that says ok for a line that
    never ran is how a task finishes having done nothing."""
    c = client()
    handle(c, "computer.commands", {"cmds": [{"line": "click", "cmd_id": "c2"}]})
    assert c.report.commands and c.report.commands[0]["ok"] is False
    assert c.report.refused, c.report.commands
    result = c._ws.of_kind("computer.command.results")[0]["data"]["results"][0]
    assert result["ok"] is False and result["error"]


def test_a_confirmation_is_refused_when_there_is_nobody_to_ask() -> None:
    """There is no approve flag any more: a client with no one to ask says no.

    It used to answer with whatever it was constructed with, which made a shipped
    build approve its own confirmations.
    """
    c = client()
    handle(c, "confirm.request", {"confirm_id": "k1", "question": "click Buy?"})
    assert c.report.confirms and c.report.confirms[0]["confirm_id"] == "k1"
    reply = c._ws.of_kind("confirm.reply")[0]["data"]
    assert reply["confirm_id"] == "k1"
    assert reply["approved"] is False
    # And nothing behind the verdict: no reading of a person's input, which is what
    # `engine/answered.py` needs before it will treat this as an answer at all. The
    # reply carries an `evidence` field now, and for a client with nobody to ask it is
    # empty - the assertion is on that, not on the exact shape of the whole message.
    assert reply.get("evidence") is None


def test_words_are_shown_and_kept() -> None:
    c = client()
    handle(c, "say", {"text": "I found the file."})
    assert c.report.said == ["I found the file."]


def test_a_task_update_a_plan_and_an_error_are_kept_apart() -> None:
    c = client()
    handle(c, "task.updated", {"task_id": 1, "state": "done", "title": "open it"})
    handle(c, "computer.plan", {"steps": ["click 10 10"]})
    handle(c, "computer.label.updated", {"label": "Working"})
    handle(c, "error", {"code": "missing_key", "message": "no key"})
    assert c.report.done_titles == ["open it"]
    assert len(c.report.plans) == 2
    assert c.report.errors[0]["code"] == "missing_key"


def test_an_event_callback_sees_every_message_the_client_handles() -> None:
    seen: list[str] = []
    c = client(on_event=lambda event: seen.append(str(event.get("type"))))
    handle(c, "say", {"text": "hi"})
    handle(c, "error", {"code": "x", "message": "y"})
    assert seen == ["say", "error"]


class ScriptedWs(Ws):
    """A socket that answers with a fixed list, in order."""

    def __init__(self, incoming: list[Any]) -> None:
        super().__init__()
        self.incoming = incoming

    async def recv(self) -> Any:
        return self.incoming.pop(0)


def test_media_from_the_brain_is_skipped_and_an_empty_message_ends_the_read() -> None:
    """Voice out is a binary frame the client has nothing to do with yet, and an
    empty message is the socket saying it is done."""
    c = client()
    c._ws = ScriptedWs([b"\x00\x01\x02", '{"type": "say", "data": {"text": "hi"}}', ""])
    assert asyncio.run(c._next()) == {"type": "say", "data": {"text": "hi"}}
    assert asyncio.run(c._next()) is None
