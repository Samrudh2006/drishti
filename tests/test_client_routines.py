"""The client's half of the routines lane: the catalogue it sends, and the one it keeps.

`routines.set` is the lane that was built at both ends and open in the middle: the
protocol names it, the brain validates it and replays a named plan on "run
<name>", and no shipped client ever sent one, so the session's catalogue was
always empty and the lane could not fire. The tests here are about the sender
and not about the handler, because a test that a handler works is exactly what
passed for months while nothing called it.

The rules these hold to:

* the capability is advertised, or the brain never says it would accept a catalogue;
* `routines.set` goes out once the session says it will take one, and is never sent
  to a brain that did not;
* a routine the brain offers is kept, and the next session registers it;
* a row the brain would refuse is left out and named, because a refused
  `routines.set` is an error and an error closes the session;
* words that are not a routine are still the brain's, unchanged.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from drishti.client import routines as store
from drishti.client.app import Client
from drishti.client.dispatch import Dispatcher


class Ws:
    """A socket that records what the client sent, and answers with what it is told to."""

    def __init__(self, answers: list[dict[str, Any]] | None = None) -> None:
        self.sent: list[dict[str, Any]] = []
        self.answers = list(answers or [])
        self.closed = False

    async def send(self, payload: str) -> None:
        self.sent.append(json.loads(payload))

    async def recv(self) -> str:
        if not self.answers:
            await asyncio.sleep(0)
            return ""
        return json.dumps(self.answers.pop(0))

    async def close(self) -> None:
        self.closed = True

    def of_kind(self, kind: str) -> list[dict[str, Any]]:
        return [m for m in self.sent if m.get("type") == kind]


PLAN = {
    "request": "open the notes",
    "target": "Notes",
    "steps": [
        {"action": "press", "role": "AXButton", "label": "Inbox"},
        {"action": "plan"},
    ],
}


@pytest.fixture(autouse=True)
def state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Every test owns its state folder, so a routine kept here is nowhere else."""
    monkeypatch.setenv("DRISHTI_STATE_DIR", str(tmp_path))
    return tmp_path


def client(**kwargs: Any) -> Client:
    made = Client("ws://127.0.0.1:1/v1/session", dispatcher=Dispatcher(mode="dry-run"), **kwargs)
    made._ws = Ws()
    return made


def handle(c: Client, kind: str, data: Any) -> None:
    asyncio.run(c._handle({"type": kind, "data": data}))


def test_the_client_says_it_keeps_routines() -> None:
    """The brain only offers a catalogue to a client that advertises one.

    Without this line the session never says `routines`, `routines.set` is never
    sent, and every "run <name>" is answered "unknown routine" - the shape of the
    defect: a feature whose switch nothing turns on.
    """
    assert "routines" in client().capabilities()


def test_a_session_that_accepts_routines_is_sent_the_catalogue(monkeypatch: pytest.MonkeyPatch, state: Path) -> None:
    """The sender itself: `open()` must put `routines.set` on the wire.

    This is the assertion that would have caught the defect in the first place. It
    drives the real `open()`, over a fake socket, with a real file on disk.
    """
    store.write_rows([{"name": "open the notes", "plan": PLAN}])
    socket_ = Ws([{"type": "session.created", "data": {"session": "s1", "brain": "drishti/0.2", "routines": True}}])
    c = client()

    async def connect(address: str, **kwargs: object) -> Ws:
        return socket_

    import websockets

    monkeypatch.setattr(websockets, "connect", connect)
    asyncio.run(c.open(1.0))

    created = socket_.of_kind("session.create")
    assert created and "routines" in created[0]["data"]["capabilities"]
    sent = socket_.of_kind("routines.set")
    assert len(sent) == 1, socket_.sent
    assert sent[0]["data"]["routines"] == [{"name": "open the notes", "plan": PLAN}]
    assert c.routines == [{"name": "open the notes", "plan": PLAN}]


def test_a_brain_that_did_not_accept_routines_is_not_sent_one(monkeypatch: pytest.MonkeyPatch) -> None:
    """A catalogue to a brain that never said it takes one is an error that closes the session."""
    socket_ = Ws([{"type": "session.created", "data": {"session": "s1", "brain": "drishti/0.2"}}])
    c = client()

    async def connect(address: str, **kwargs: object) -> Ws:
        return socket_

    import websockets

    monkeypatch.setattr(websockets, "connect", connect)
    asyncio.run(c.open(1.0))
    assert socket_.of_kind("routines.set") == []


def test_an_offered_routine_is_kept_and_registered(monkeypatch: pytest.MonkeyPatch, state: Path) -> None:
    """The brain offers a plan on task.updated; the client keeps it and tells the session."""
    c = client()
    c.report.session = {"routines": True}
    handle(c, "task.updated", {"task_id": 1, "state": "done", "title": "open the notes", "routine": PLAN})

    assert c._ws.of_kind("routines.set")[-1]["data"]["routines"] == [{"name": "open the notes", "plan": PLAN}]
    kept = json.loads((state / "routines.json").read_text(encoding="utf-8"))
    assert kept["routines"] == [{"name": "open the notes", "plan": PLAN}]


def test_the_kept_catalogue_is_what_the_next_session_registers(monkeypatch: pytest.MonkeyPatch, state: Path) -> None:
    """Kept in one session, replayed in the next: the two halves are one lane, not two."""
    c = client()
    c.report.session = {"routines": True}
    handle(c, "task.updated", {"task_id": 1, "state": "done", "title": "open the notes", "routine": PLAN})

    socket_ = Ws([{"type": "session.created", "data": {"session": "s2", "brain": "drishti/0.2", "routines": True}}])
    second = client()

    async def connect(address: str, **kwargs: object) -> Ws:
        return socket_

    import websockets

    monkeypatch.setattr(websockets, "connect", connect)
    asyncio.run(second.open(1.0))
    assert socket_.of_kind("routines.set")[0]["data"]["routines"] == [{"name": "open the notes", "plan": PLAN}]


def test_a_row_the_brain_would_refuse_is_named_and_left_out(state: Path) -> None:
    """A refused `routines.set` closes the session, so a bad row may not be sent.

    The row here has a coordinate in it, which a routine never carries.
    """
    (state / "routines.json").write_text(
        json.dumps(
            {
                "routines": [
                    {"name": "open the notes", "plan": PLAN},
                    {"name": "bad", "plan": {"request": "x", "target": "y", "steps": [{"action": "click", "x": 4}]}},
                ]
            }
        ),
        encoding="utf-8",
    )
    rows, complaints = store.read_rows()
    assert [row["name"] for row in rows] == ["open the notes"]
    assert len(complaints) == 1 and "left out" in complaints[0]


def test_a_file_that_is_not_json_is_refused_out_loud(state: Path) -> None:
    """An empty catalogue is a person with no routines; a broken file is a fault, not silence."""
    (state / "routines.json").write_text("{ not json", encoding="utf-8")
    rows, complaints = store.read_rows()
    assert rows == []
    assert complaints and "not JSON" in complaints[0]


def test_a_catalogue_past_the_cap_is_trimmed_to_what_the_brain_accepts(state: Path) -> None:
    """The brain refuses more rows than it accepts, so the oldest go before it is asked."""
    rows = [{"name": f"routine {n}", "plan": PLAN} for n in range(store.CAP + 3)]
    store.write_rows(rows)
    kept, complaints = store.read_rows()
    assert len(kept) == store.CAP
    assert kept[-1]["name"] == f"routine {store.CAP + 2}"
    assert complaints and str(store.CAP) in complaints[0]


def test_the_same_request_twice_replaces_its_routine(state: Path) -> None:
    """One name, one plan: the brain refuses two rows with one name."""
    c = client()
    c.report.session = {"routines": True}
    handle(c, "task.updated", {"task_id": 1, "state": "done", "title": "open the notes", "routine": PLAN})
    later = {**PLAN, "steps": [{"action": "press", "role": "AXButton", "label": "Inbox"}]}
    handle(c, "task.updated", {"task_id": 2, "state": "done", "title": "open the notes", "routine": later})
    kept = json.loads((state / "routines.json").read_text(encoding="utf-8"))["routines"]
    assert len(kept) == 1 and kept[0]["plan"]["steps"] == later["steps"]


def test_words_that_are_not_a_routine_are_still_the_brain_s() -> None:
    """A person's words reach the brain unchanged: nothing here reads them."""
    c = client()
    asyncio.run(c.say("open the notes"))
    assert c._ws.of_kind("input.text.append")[0]["data"]["text"] == "open the notes"


def test_what_this_client_sends_is_what_the_brain_reads(state: Path) -> None:
    """The two ends of the lane, held to one shape without a socket between them.

    A `routines.set` the brain refuses is an error that closes the session, so the
    file's own rows are put through the brain's reader here: a field this client
    keeps that the brain does not read, or the other way round, fails here instead
    of in a person's session.
    """
    from drishti.server.routines import catalog

    store.write_rows([{"name": "open the notes", "plan": PLAN}])
    rows, complaints = store.read_rows()
    assert complaints == []
    taken = catalog({"routines": rows})
    assert list(taken) == ["open the notes"]
    assert taken["open the notes"].request == "open the notes"


def test_the_task_list_sends_the_three_events_the_brain_handles() -> None:
    """Re-run, dismiss and finish: one control surface, one sender.

    The app draws the task list and, until this existed, could do nothing with it - the
    three events were handled by the brain and sent by no client. The assertion is on
    what goes out, because a sender that is missing is what the tests never noticed.
    """
    c = client()
    asyncio.run(c.task_action("activate", 7))
    asyncio.run(c.task_action("dismiss", 7))
    asyncio.run(c.task_action("finish", 7))
    assert c._ws.of_kind("task.activate")[0]["data"] == {"task_id": 7}
    assert c._ws.of_kind("task.dismiss")[0]["data"] == {"task_id": 7}
    assert c._ws.of_kind("task.finish")[0]["data"] == {"task_id": 7}
    with pytest.raises(ValueError, match="unknown task action"):
        asyncio.run(c.task_action("delete", 7))
