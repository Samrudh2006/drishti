"""Who answers the screen question, and what the answer is.

Measured on 20 December 2026: a task posted to the setup page was accepted and then
never appeared. The brain was waiting on `consent.request`; the page's own state said
`consent.needed: false`; nothing told the person anything. The cause was a contract
read wrong - `on_consent` answers "could the question be shown", not "yes" - so a client
that returned True without sending `consent.reply` left the brain waiting for an answer
nobody could give.

A dry run carries nothing out, so it has nothing to consent to and must answer the
question itself. Every other mode asks, and a client with no surface says no at once
rather than inventing a yes or leaving the brain waiting.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from drishti.client.app import Client


class _RecordingSocket:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, payload: str) -> None:
        self.sent.append(json.loads(payload))


def _client(**kwargs: Any) -> Client:
    client = Client("ws://127.0.0.1:1/v1/session", mode="dry-run", seconds=1, **kwargs)
    client._ws = _RecordingSocket()  # type: ignore[assignment]
    return client


def _ask(client: Client, consent_id: str = "c1") -> None:
    asyncio.run(client._handle({"type": "consent.request", "data": {"consent_id": consent_id, "lines": ["the screen"]}}))


def test_a_dry_run_answers_the_screen_question_itself() -> None:
    """Nothing is carried out, so the client answers rather than leaving it pending."""
    client = _client(auto_consent=True)
    _ask(client)
    assert client.pending_consent is None, "the question was left pending in a mode that carries nothing out"
    assert client._ws.sent == [  # type: ignore[attr-defined]
        {"type": "consent.reply", "data": {"consent_id": "c1", "approved": True}}
    ]


def test_without_a_surface_the_client_says_no_rather_than_guessing() -> None:
    """No panel is not a yes: the brain is told at once, in words it can act on."""
    client = _client(on_consent=None)
    _ask(client)
    reply = client._ws.sent[0]["data"]  # type: ignore[attr-defined]
    assert reply["approved"] is False
    assert reply["unavailable"] is True


def test_a_surface_that_opens_leaves_the_answer_to_the_person() -> None:
    """`on_consent` True means the question is on screen, not that it was answered."""
    client = _client(on_consent=lambda asked: True)
    _ask(client)
    assert client._ws.sent == []  # type: ignore[attr-defined]
    assert client.consent_state()["needed"] is True
