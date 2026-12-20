"""The yes before the first picture of the screen.

A capture is the one thing in a run a person cannot take back, and it used to happen
on the first task with nobody asked: the page said "it looks at the screen" and that
was the whole of it. Three claims are held down here.

* The question is the disclosure itself, line by line, and it is asked where the
  capture starts - in the session, not in a page a person can close.
* No answer, an answer from a surface that cannot show the list, and a no are all the
  same answer: the run does not look, and says so.
* The yes is kept per set of recipients, so adding a provider asks again and running
  the same setup twice does not.
"""

from __future__ import annotations

import asyncio
import json
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from drishti import config as config_module
from drishti.client import setup
from drishti.client.app import Client
from drishti.client.dispatch import Dispatcher
from drishti.engine import consent
from drishti.server.dispatch import ConsentNeeded
from drishti.server.session import Session


class FakeWs:
    """A client is attached, so this session is not a local one."""

    async def send(self, payload: str) -> None:
        return None


def cfg_for(tmp_path: Path, **overrides: Any) -> config_module.Config:
    fields: dict[str, Any] = {
        "provider": "openai:gpt-4.1",
        "decider": "local",
        "stt": "whisper-local",
        "data_dir": str(tmp_path),
    }
    fields.update(overrides)
    return config_module.Config(**fields)


@pytest.fixture(autouse=True)
def no_forced_consent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(consent.ENV, raising=False)


def session_for(tmp_path: Path, **overrides: Any) -> Session:
    built = Session(cfg_for(tmp_path, **overrides), ws=FakeWs())  # type: ignore[arg-type]
    built.platform = "windows"
    return built


# ------------------------------------------------------------------ the record
def test_the_question_is_the_disclosure_itself(tmp_path: Path) -> None:
    cfg = cfg_for(tmp_path)
    lines = consent.lines(cfg)
    assert lines[0] == "What leaves this machine while Drishti works:"
    assert any("planner -> api.openai.com" in line for line in lines)
    assert any("microphone" in line for line in lines)


def test_a_yes_is_kept_for_this_set_of_recipients(tmp_path: Path) -> None:
    cfg = cfg_for(tmp_path)
    assert not consent.accepted(cfg)
    consent.record(cfg)
    assert consent.accepted(cfg)
    # The same setup again is the same set, whatever order the fields were written in.
    assert consent.accepted(cfg_for(tmp_path))


def test_a_new_recipient_asks_again(tmp_path: Path) -> None:
    consent.record(cfg_for(tmp_path))
    moved = cfg_for(tmp_path, provider="openrouter:qwen/qwen3-vl-8b")
    assert not consent.accepted(moved), "a different planner is a different set"
    other_screen = cfg_for(tmp_path, decider="openai:gpt-4.1")
    assert not consent.accepted(other_screen), "a hosted safety check receives the screen too"


def test_a_file_that_cannot_be_read_is_not_a_yes(tmp_path: Path) -> None:
    consent.path(cfg_for(tmp_path)).write_text("{not json", encoding="utf-8")
    assert not consent.accepted(cfg_for(tmp_path))


def test_the_file_names_what_was_agreed_to(tmp_path: Path) -> None:
    cfg = cfg_for(tmp_path)
    consent.record(cfg)
    held = json.loads(consent.path(cfg).read_text(encoding="utf-8"))
    entry = held["accepted"][consent.key(cfg)]
    assert "planner -> api.openai.com" in entry["recipients"]


# ----------------------------------------------------------------- the session
def test_the_session_asks_with_the_disclosure_and_records_a_yes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = session_for(tmp_path)
    asked: dict[str, Any] = {}

    async def answer(token: Any, kind: Any, timeout: Any, **data: Any) -> Any:
        asked.update({"kind": kind, "data": data, "timeout": timeout})
        return {"approved": True}

    monkeypatch.setattr(session, "request", answer)
    asyncio.run(session.require_consent())
    assert asked["kind"] == "consent.request"
    assert asked["data"]["lines"][0] == "What leaves this machine while Drishti works:"
    assert asked["timeout"] == consent.ANSWER_S
    assert consent.accepted(session.cfg), "the yes was not kept"


def test_a_question_that_is_never_answered_does_not_look(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    session = session_for(tmp_path)

    async def no_answer(token: Any, kind: Any, timeout: Any, **data: Any) -> Any:
        return None

    monkeypatch.setattr(session, "request", no_answer)
    with pytest.raises(ConsentNeeded):
        asyncio.run(session.require_consent())
    assert not consent.accepted(session.cfg)


def test_a_no_does_not_look(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    session = session_for(tmp_path)

    async def refused(token: Any, kind: Any, timeout: Any, **data: Any) -> Any:
        return {"approved": False}

    monkeypatch.setattr(session, "request", refused)
    with pytest.raises(ConsentNeeded):
        asyncio.run(session.require_consent())
    assert not consent.accepted(session.cfg)


def test_a_session_with_no_window_to_ask_in_does_not_look(tmp_path: Path) -> None:
    session = Session(cfg_for(tmp_path), ws=None)  # type: ignore[arg-type]
    session.platform = "windows"
    with pytest.raises(ConsentNeeded):
        asyncio.run(session.require_consent())


def test_a_second_session_does_not_ask_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    first = session_for(tmp_path)

    async def answer(token: Any, kind: Any, timeout: Any, **data: Any) -> Any:
        return {"approved": True}

    monkeypatch.setattr(first, "request", answer)
    asyncio.run(first.require_consent())

    second = session_for(tmp_path)
    asked: list[Any] = []

    async def again(token: Any, kind: Any, timeout: Any, **data: Any) -> Any:
        asked.append(kind)
        return {"approved": True}

    monkeypatch.setattr(second, "request", again)
    asyncio.run(second.require_consent())
    assert asked == []


def test_a_scripted_planner_is_not_asked(tmp_path: Path) -> None:
    """It replays a fixed script and never reads the screen, which is what CI runs."""
    assert session_for(tmp_path, provider="fake:demo").consent_given()


def test_the_variable_answers_without_a_question(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    session = session_for(tmp_path)
    monkeypatch.setenv(consent.ENV, "yes")
    assert session.consent_given()
    monkeypatch.setenv(consent.ENV, "no")
    assert not session.consent_given(), "a machine told not to look does not look"


def test_capture_itself_refuses_without_the_yes(tmp_path: Path) -> None:
    """A call can reach capture without going through a task: Live, an MCP client."""
    session = session_for(tmp_path)
    with pytest.raises(ConsentNeeded):
        session.start_capture("observe")


def test_the_answer_resolves_the_question_that_was_asked(tmp_path: Path) -> None:
    session = session_for(tmp_path)

    async def run() -> Any:
        asking = asyncio.create_task(session.request("consent:x", "consent.request", 5.0, consent_id="consent:x"))
        await asyncio.sleep(0)
        answered = await session.call("consent.reply", consent_id="consent:x", approved=True)
        return answered, await asking

    answered, question = asyncio.run(run())
    assert answered == {"answered": True, "approved": True}
    assert question["approved"] is True


def test_an_answer_to_a_question_nobody_asked_stands_for_nothing(tmp_path: Path) -> None:
    session = session_for(tmp_path)
    answered = asyncio.run(session.call("consent.reply", consent_id="consent:nothing", approved=True))
    assert answered == {"answered": False, "approved": False}


# -------------------------------------------------------------------- the page
def test_the_panel_reads_the_question_and_carries_the_answer(tmp_path: Path) -> None:
    answered: list[bool] = []
    page = setup.SetupServer(
        cfg=config_module.Config(),
        token="t",
        probe=lambda *_a, **_k: None,
        consent=lambda: {
            "needed": True,
            "lines": ["What leaves this machine:", "  planner -> x"],
            "consent_id": "consent:x",
        },
        answer_consent=lambda approved, key: answered.append(approved) or {"answered": True, "consent_id": key},
    )
    url = page.start()
    try:
        with urllib.request.urlopen(url + "api/state", timeout=5) as answer:
            state = json.loads(answer.read())
        assert state["consent"]["needed"] is True
        assert state["consent"]["lines"][0] == "What leaves this machine:"
        request = urllib.request.Request(
            url + "api/consent",
            data=json.dumps({"approved": True, "consent_id": state["consent"]["consent_id"]}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=5) as answer:
            result = json.loads(answer.read())
        assert answered == [True]
        assert result["answered"] is True and result["consent_id"] == "consent:x"
    finally:
        page.stop()


# ------------------------------------------------------------------- the client
class Ws:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, payload: str) -> None:
        self.sent.append(json.loads(payload))

    def of_kind(self, kind: str) -> list[dict[str, Any]]:
        return [message for message in self.sent if message.get("type") == kind]


def client(**kwargs: Any) -> Client:
    made = Client("ws://127.0.0.1:1/v1/session", dispatcher=Dispatcher(mode="dry-run"), **kwargs)
    made._ws = Ws()  # type: ignore[assignment]
    return made


def test_a_client_with_no_surface_says_so_at_once() -> None:
    """No panel means nobody was asked, and a client does not answer for a person."""
    c = client()
    asyncio.run(c._handle({"type": "consent.request", "data": {"consent_id": "consent:x", "lines": ["a"]}}))
    reply = c._ws.of_kind("consent.reply")[0]["data"]  # type: ignore[attr-defined]
    assert reply == {"consent_id": "consent:x", "approved": False, "unavailable": True}
    assert c.consent_state()["needed"] is False


def test_a_client_with_a_panel_waits_for_the_person() -> None:
    shown: list[dict[str, Any]] = []
    c = client(on_consent=lambda asked: shown.append(asked) or True)
    asyncio.run(c._handle({"type": "consent.request", "data": {"consent_id": "consent:x", "lines": ["a", "b"]}}))
    assert shown and shown[0]["consent_id"] == "consent:x"
    assert c._ws.of_kind("consent.reply") == [], "the client answered for the person"  # type: ignore[attr-defined]
    assert c.consent_state() == {"needed": True, "lines": ["a", "b"], "consent_id": "consent:x"}
    asyncio.run(c.answer_consent(True))
    reply = c._ws.of_kind("consent.reply")[0]["data"]  # type: ignore[attr-defined]
    assert reply == {"consent_id": "consent:x", "approved": True}
    assert c.consent_state()["needed"] is False


def test_a_panel_that_could_not_open_is_the_same_as_none() -> None:
    c = client(on_consent=lambda asked: False)
    asyncio.run(c._handle({"type": "consent.request", "data": {"consent_id": "consent:y", "lines": ["a"]}}))
    reply = c._ws.of_kind("consent.reply")[0]["data"]  # type: ignore[attr-defined]
    assert reply["unavailable"] is True and reply["approved"] is False


def test_a_stale_panel_click_and_close_cannot_answer_or_dismiss_a_new_question() -> None:
    c = client(on_consent=lambda _: True)

    async def exchange() -> None:
        await c._handle({"type": "consent.request", "data": {"consent_id": "consent:new", "lines": ["new"]}})
        assert await c.answer_consent(True, consent_id="consent:old") == {"answered": False}
        await c._handle({"type": "consent.closed", "data": {"consent_id": "consent:old"}})
        assert c.consent_state()["consent_id"] == "consent:new"
        await c._handle({"type": "consent.closed", "data": {"consent_id": "consent:new"}})
        assert not c.consent_state()["needed"]

    asyncio.run(exchange())
    assert c._ws.of_kind("consent.reply") == []  # type: ignore[attr-defined]
