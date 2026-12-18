"""A mode tab does what it looks like it does: the session changes mode.

On the build before this, pressing Dry run, Background or Drive recorded the request and
painted nothing, because the client had no path to the session's mode. A tab that looks
like a button and does nothing is the complaint that started tonight, one layer up.

The session already had the setter - `Session.call(op="set_mode")` with `validate_mode`
and `idle()` in the right places - so this is the connection, not a new feature.

What is held here:

* the client asks over its own channel rather than changing anything locally;
* the panel paints the mode the session reports, and nothing else;
* the session's own validation refuses a mode it does not offer, and drive without
  consent, which is why a press cannot paint a mode nothing agreed to.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from drishti.client.app import Client


class Socket:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, message: Any) -> None:
        self.sent.append(json.loads(message))


def _client() -> tuple[Client, Socket]:
    client = Client("ws://127.0.0.1:1/v1/session", seconds=5.0)
    sock = Socket()
    client._ws = sock  # type: ignore[assignment]
    return client, sock


def test_a_press_asks_the_session_over_the_client_s_own_channel() -> None:
    client, sock = _client()

    asyncio.run(client.set_mode("drive"))

    assert sock.sent == [{"type": "client.set_mode", "data": {"mode": "drive"}}], sock.sent


def test_the_panel_paints_the_mode_the_session_reports() -> None:
    client, _ = _client()
    painted: list[str] = []
    client.on_mode = painted.append

    asyncio.run(client._handle({"type": "mode", "data": {"mode": "background"}}))

    assert painted == ["background"], "the panel did not take the session's answer"


def test_the_session_refuses_a_mode_it_does_not_offer_and_drive_without_consent() -> None:
    from drishti.server.session import MODES, Session

    assert "drive" in MODES
    validate = Session.validate_mode

    class Fake:
        modes = {"dry-run", "background", "drive"}
        consent = False

        def validate_mode(self, mode: Any) -> Any:
            return validate(self, mode)

    with pytest.raises(ValueError):
        Fake().validate_mode("yolo")
    with pytest.raises(ValueError):
        Fake().validate_mode("drive")  # drive needs consent, and there is none
    assert Fake().validate_mode("background") is None


def test_a_refused_mode_says_why_in_the_session_s_own_words() -> None:
    """A press that changes nothing and says nothing is the complaint, so it says why."""
    from drishti.pill.model import PillModel

    client, _ = _client()
    refused: list[str] = []
    painted: list[str] = []
    client.on_refused = refused.append
    client.on_mode = painted.append

    asyncio.run(
        client._handle(
            {"type": "mode", "data": {"mode": "dry-run", "refused": "drive requires explicit app consent"}}
        )
    )

    assert refused == ["drive requires explicit app consent"]
    assert painted == [], "a refused press painted a mode the session is not in"

    model = PillModel().set_mode("dry-run").refused_note("drive requires explicit app consent")
    assert model.mode_note() == "drive requires explicit app consent"
    assert PillModel().set_mode("background").mode_note() != "drive requires explicit app consent", (
        "a refusal outlived the press it belonged to"
    )
