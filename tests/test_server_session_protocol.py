"""The brain's side of the wire, message by message.

`Session.receive` is where a client's protocol turns into what the brain does:
a frame's metadata, the end of a push to talk, typed text, a state report, a
plan reply, a stop, a confirmation, a routine set, memory, a drawing event, a
task activation. Each case below feeds one message and asserts what the session
did with it - the state it changed, the error it raised, or the line it emitted.

The session is the real one; only the websocket is a recorder, because what the
brain sends is what the test is reading.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from drishti.config import Config
from drishti.engine.commands import MAX_TYPE_CHARS
from drishti.server.session import HEADER, MAX_TALK_S, Session


class Ws:
    """A websocket that keeps what the brain sent."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, payload: str) -> None:
        self.sent.append(json.loads(payload))

    def of_kind(self, kind: str) -> list[dict[str, Any]]:
        return [m for m in self.sent if m.get("type") == kind]


def session() -> Session:
    return Session(Config(), ws=Ws())


def send(s: Session, kind: str, data: Any) -> Any:
    return asyncio.run(s.receive(json.dumps({"type": kind, "data": data})))


# ---------------------------------------------------------------- the envelope


def test_a_message_whose_data_is_not_an_object_is_refused() -> None:
    s = session()
    with pytest.raises(ValueError, match="invalid event data"):
        send(s, "client.state", ["not", "a", "dict"])


def test_an_event_the_brain_does_not_know_is_refused_by_name() -> None:
    with pytest.raises(ValueError, match="unknown event"):
        send(session(), "client.teleport", {})


def test_a_frame_metadata_message_needs_a_whole_sequence_number() -> None:
    s = session()
    with pytest.raises(ValueError, match="invalid frame metadata"):
        send(s, "media.frame.meta", {"seq": "3"})
    with pytest.raises(ValueError, match="invalid frame metadata"):
        send(s, "media.frame.meta", {"seq": 1, "display": -1})


def test_frame_metadata_lands_on_the_frame_it_names() -> None:
    s = session()
    from drishti.engine.types import Frame

    frame = s.ring.push(Frame(jpeg=b"\xff\xd8\xff\xd9", width=10, height=6, t=1.0))
    frame.meta["client_ts"] = 5.0
    send(s, "media.frame.meta", {"seq": frame.seq, "display": 1, "scale": 2, "captured": 4.5})
    assert frame.meta["display"] == 1 and frame.meta["scale"] == 2
    assert frame.meta["captured"] == 4.5, "a capture time at or before the frame's own is kept"


def test_a_capture_time_after_the_frame_is_not_trusted() -> None:
    s = session()
    from drishti.engine.types import Frame

    frame = s.ring.push(Frame(jpeg=b"\xff\xd8\xff\xd9", width=10, height=6, t=1.0))
    frame.meta["client_ts"] = 5.0
    send(s, "media.frame.meta", {"seq": frame.seq, "captured": 9.0})
    assert "captured" not in frame.meta, "a frame cannot be captured after it arrived"


# ------------------------------------------------------------------ the audio


def test_push_to_talk_with_no_audio_says_so() -> None:
    s = session()
    send(s, "input.audio.end", {})
    errors = s.ws.of_kind("error")  # type: ignore[attr-defined]
    assert errors and errors[-1]["data"]["code"] == "audio_empty"
    assert "hold the talk keys" in errors[-1]["data"]["message"]


def test_push_to_talk_that_ran_too_long_drops_the_audio_and_says_so() -> None:
    s = session()
    s.audio.extend(b"\0\0" * 10)
    s.audio_overflow = True
    send(s, "input.audio.end", {})
    errors = s.ws.of_kind("error")  # type: ignore[attr-defined]
    assert errors[-1]["data"]["code"] == "audio"
    assert s.audio_overflow is False
    assert not s.audio, "the overlong audio is thrown away, not transcribed"


def test_a_second_utterance_while_the_first_is_transcribing_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    s = session()

    async def slow(pcm: Any) -> None:
        await asyncio.sleep(5)

    monkeypatch.setattr(s, "listen", slow)

    async def go() -> None:
        s.audio.extend(b"\0\0" * 10)
        await s.receive(json.dumps({"type": "input.audio.end", "data": {}}))
        s.audio.extend(b"\0\0" * 10)
        await s.receive(json.dumps({"type": "input.audio.end", "data": {}}))
        s.transcription.cancel()

    asyncio.run(go())
    errors = s.ws.of_kind("error")  # type: ignore[attr-defined]
    assert errors[-1]["data"]["code"] == "audio_busy"


def test_typed_text_becomes_a_user_task(monkeypatch: pytest.MonkeyPatch) -> None:
    s = session()
    started: list[dict[str, Any]] = []

    async def start(text: str, **kw: Any) -> Any:
        started.append({"text": text, **kw})
        return {}

    monkeypatch.setattr(s, "start", start)
    send(s, "input.text.append", {"text": "open the notes"})
    assert started == [{"text": "open the notes", "user": True}]


def test_a_replayed_title_never_becomes_a_user_task(monkeypatch: pytest.MonkeyPatch) -> None:
    s = session()
    started: list[dict[str, Any]] = []

    async def start(text: str, **kw: Any) -> Any:
        started.append({"text": text, **kw})
        return {}

    monkeypatch.setattr(s, "start", start)
    send(s, "input.text.append", {"text": "open the notes", "replay": True})
    assert started[0]["user"] is False, "a replayed title may be model text"


def test_a_replay_flag_that_is_not_a_boolean_is_refused() -> None:
    with pytest.raises(ValueError, match="invalid replay flag"):
        send(session(), "input.text.append", {"text": "x", "replay": "yes"})


def test_a_routine_only_text_must_match_a_saved_routine() -> None:
    with pytest.raises(ValueError, match="unknown routine"):
        send(session(), "input.text.append", {"text": "do the thing", "routine_only": True})


# ------------------------------------------------------------------- the state


def test_a_state_report_is_kept_and_an_older_focus_is_forgotten() -> None:
    s = session()
    s.state["ax_focus"] = "an old field"
    send(s, "client.state", {"frontmost": "Chrome"})
    assert s.state["frontmost"] == "Chrome"
    assert "ax_focus" not in s.state, "a report without focus means nothing is focused"


def test_withdrawing_drive_consent_stops_the_run_and_drops_to_a_dry_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    s = session()
    stopped: list[bool] = []

    async def stop() -> None:
        stopped.append(True)

    monkeypatch.setattr(s, "stop", stop)
    s.mode = "drive"
    s.consent = True
    send(s, "client.state", {"drive_consent": False})
    assert s.consent is False
    assert s.mode == "dry-run"
    assert stopped == [True]


def test_held_keys_that_are_not_strings_are_refused() -> None:
    with pytest.raises(ValueError, match="invalid held keys"):
        send(session(), "client.state", {"held": [1, 2]})


# ------------------------------------------------------- plans and confirmations


def test_a_plan_reply_resolves_the_waiting_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    s = session()
    loop = asyncio.new_event_loop()
    try:
        future: asyncio.Future[bool] = loop.create_future()
        s._plan_reply = future
        loop.run_until_complete(s.receive(json.dumps({"type": "plan.reply", "data": {"approved": True}})))
        assert future.result() is True
    finally:
        loop.close()


def test_a_confirmation_resolves_by_its_id(monkeypatch: pytest.MonkeyPatch) -> None:
    s = session()
    resolved: list[tuple[str, Any]] = []
    monkeypatch.setattr(s, "resolve", lambda key, value: resolved.append((key, value)))
    s.cmd_id = "c1"
    s.pending_detail["c2"] = {"kind": "confirm.request"}
    send(s, "confirm.reply", {"confirm_id": "c1", "approved": True})
    send(s, "confirm.reply", {"confirm_id": "expired", "approved": True})
    send(s, "confirm.reply", {"confirm_id": "c2", "approved": True})
    # The whole reply reaches the gate: who answered and when are part of the
    # answer, and the gate refuses a yes that cannot have come from a person.
    assert len(resolved) == 1
    key, value = resolved[0]
    assert key == "c2"
    assert value["approved"] is True
    assert isinstance(value["answered_at"], float)


def test_a_stop_message_stops_the_running_task(monkeypatch: pytest.MonkeyPatch) -> None:
    s = session()
    stopped: list[bool] = []

    async def stop() -> None:
        stopped.append(True)

    monkeypatch.setattr(s, "stop", stop)
    send(s, "stop", {})
    assert stopped == [True]


def test_a_nack_scoped_to_escape_stops_live_as_well(monkeypatch: pytest.MonkeyPatch) -> None:
    s = session()
    calls: list[str] = []

    async def stop() -> None:
        calls.append("stop")

    async def live_stop() -> None:
        calls.append("live_stop")

    monkeypatch.setattr(s, "stop", stop)
    monkeypatch.setattr(s, "live_stop", live_stop)
    send(s, "computer.input.nack", {"scope": "escape"})
    assert calls == ["stop", "live_stop"]


# ------------------------------------------------------------------ the settings


def test_routines_cannot_be_set_by_a_client_that_never_offered_them() -> None:
    with pytest.raises(ValueError, match="routines unavailable"):
        send(session(), "routines.set", {"routines": []})


def test_routines_are_taken_from_a_client_that_did_offer_them() -> None:
    s = session()
    s.capabilities = {"routines"}
    send(
        s,
        "routines.set",
        {
            "routines": [
                {
                    "name": "morning",
                    "plan": {"request": "open the notes", "target": "Notes", "steps": [{"action": "plan"}]},
                }
            ]
        },
    )
    assert s.routines, "the catalogue is kept"


def test_memory_is_kept_and_refused_when_it_is_too_long() -> None:
    s = session()
    send(s, "memory.set", {"text": "  he prefers short answers  "})
    assert s.memory == "he prefers short answers"
    with pytest.raises(ValueError, match="invalid memory"):
        send(s, "memory.set", {"text": "x" * 100000})
    with pytest.raises(ValueError, match="invalid memory"):
        send(s, "memory.set", {"text": 5})


def test_clearing_memory_also_forgets_the_earlier_tasks() -> None:
    s = session()
    s._history.append(("a task", "dry-run", "open it", "done", True))
    send(s, "memory.set", {"text": ""})
    assert s.memory == ""
    assert s._history == []


# -------------------------------------------------------------------- drawings


def test_a_drawing_event_is_refused_when_it_makes_no_sense() -> None:
    s = session()
    with pytest.raises(ValueError, match="invalid draw event"):
        send(s, "draw.event", {"kind": "not a kind"})
    with pytest.raises(ValueError, match="invalid draw ids"):
        send(s, "draw.event", {"kind": "cleared", "ids": ["not an id!"]})


def test_a_drawing_event_becomes_one_note_for_the_next_task() -> None:
    s = session()
    kind = sorted(__import__("drishti.draw", fromlist=["EVENT_KINDS"]).EVENT_KINDS)[0]
    send(s, "draw.event", {"kind": kind, "ids": [], "by": "user"})
    assert s.draw_notes, "a note is kept for the next planner turn"


# -------------------------------------------------------------------- the tasks


def test_activating_a_task_that_does_not_exist_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown task"):
        send(session(), "task.activate", {"task_id": 999})


def test_element_tables_need_a_client_bound_to_one_app() -> None:
    s = session()
    with pytest.raises(ValueError, match="element tables need a client with a target app"):
        send(s, "ax.elements", {"elements": []})


def test_a_live_stop_message_stops_live(monkeypatch: pytest.MonkeyPatch) -> None:
    s = session()
    stopped: list[bool] = []

    async def live_stop() -> None:
        stopped.append(True)

    monkeypatch.setattr(s, "live_stop", live_stop)
    send(s, "live.stop", {})
    assert stopped == [True]


def test_a_live_start_that_fails_keeps_the_session_open(monkeypatch: pytest.MonkeyPatch) -> None:
    """The client already has the reason in live.state; the session stays for a retry."""
    from drishti.server.session import LiveStartError

    s = session()

    async def refuse(provider: Any, speak: bool = False) -> None:
        raise LiveStartError("no key for that provider")

    monkeypatch.setattr(s, "live_start", refuse)
    send(s, "live.start", {"provider": "gemini-live:x"})  # does not raise


# ------------------------------------------------------- the control-plane calls


def call(s: Session, op: str, **args: Any) -> Any:
    return asyncio.run(s.call(op, **args))


def test_the_task_list_is_asked_for_by_name_and_comes_back_a_list() -> None:
    """The call answers with the store's own list, in the store's order.

    This used to assert an empty list, which was true while every session had a store to
    itself. The served session's store is now one file for the whole process, so a fresh
    session sees the queue the person already has: his work, which hiding would lose.
    What the test is for is the call, and that is what it now says. A task whose session
    is gone no longer holds the slot - `tests/test_abandoned_tasks.py` is that half.
    """
    s = session()
    got = call(s, "tasks")
    assert isinstance(got, list), got
    assert [item["task_id"] for item in got] == [task.id for task in s.tasks.list()]


def test_setting_the_mode_answers_with_the_mode_it_now_is() -> None:
    s = session()
    assert call(s, "set_mode", mode="dry-run") == {"mode": "dry-run"}
    assert s.mode == "dry-run"


def test_a_mode_the_product_does_not_have_is_refused_and_the_old_one_stays() -> None:
    s = session()
    with pytest.raises(ValueError):
        call(s, "set_mode", mode="teleport")
    assert s.mode == "dry-run"


def test_a_plan_reply_with_no_plan_waiting_says_so() -> None:
    """A yes with nothing waiting approves nothing, and the answer says that.

    It used to echo the client's own yes back at it, so a client that read the
    reply as "the plan was accepted" was told something untrue.
    """
    answered = call(session(), "plan.reply", approved=True)
    assert answered["approved"] is False
    assert answered["error"] == "no plan is waiting for an answer"


def test_stop_answers_the_client_that_asked() -> None:
    assert call(session(), "stop") == {"stopped": True}


def test_observe_with_no_frame_says_so_instead_of_returning_a_picture_of_nothing() -> None:
    with pytest.raises(ValueError, match="no screen frame"):
        call(session(), "observe")


# ------------------------------------------------------------ a voice recording


def audio(s: Session, payload: bytes, seq: int = 1, ts: float = 1.0) -> None:
    s.media(HEADER.pack(2, ts, seq) + payload)


def test_a_voice_chunk_that_is_half_a_sample_is_dropped_and_the_take_survives() -> None:
    """PCM16 is two bytes a sample, so an odd chunk cannot be played.

    It used to take the whole recording with it: one bad byte anywhere in a take
    lost everything the person said. The bad chunk goes and the rest stays.
    """
    s = session()
    audio(s, b"\x01\x02" * 5, seq=1)
    audio(s, b"\x01\x02\x03", seq=2)
    audio(s, b"\x01\x02" * 5, seq=3)
    assert len(s.audio) == 20, "the good chunks are still there"


def test_a_voice_chunk_is_kept_for_the_transcriber() -> None:
    s = session()
    audio(s, b"\x01\x02" * 10)
    assert len(s.audio) == 20


def test_talking_past_the_cap_drops_the_take_instead_of_sending_it() -> None:
    """A very long recording is not an error the user sees: it is dropped, and
    the end of the take is what tells them nothing was sent."""
    s = session()
    audio(s, b"\x00\x00" * (24000 * MAX_TALK_S + 1))
    assert s.audio_overflow is True
    assert len(s.audio) == 0
    audio(s, b"\x00\x00" * 10)  # the rest of the take is dropped silently
    assert len(s.audio) == 0


def test_a_media_message_with_an_impossible_timestamp_is_refused() -> None:
    s = session()
    with pytest.raises(ValueError, match="invalid timestamp"):
        s.media(HEADER.pack(2, float("nan"), 1) + b"\x00\x00")
    with pytest.raises(ValueError, match="invalid timestamp"):
        s.media(HEADER.pack(2, -1.0, 1) + b"\x00\x00")


# ------------------------------------------------------------- inserting an answer


def test_inserting_something_that_is_not_text_is_refused_before_anything_runs() -> None:
    s = session()
    with pytest.raises(ValueError, match="invalid answer"):
        asyncio.run(s.insert_answer(42))
    with pytest.raises(ValueError, match="invalid answer"):
        asyncio.run(s.insert_answer("   "))
    with pytest.raises(ValueError, match="invalid answer"):
        asyncio.run(s.insert_answer("x" * (MAX_TYPE_CHARS + 1)))


def test_private_mode_refuses_to_type_into_an_app_that_is_not_the_shared_one() -> None:
    """Private mode's whole promise is that the words go into one app. If that
    app is not in front, the answer is refused with a reason, not typed blind."""
    s = session()
    s.modes = ["dry-run", "drive"]
    s.consent = True
    s.target_app = "Slack"
    s.mode = "drive"
    s.state["frontmost_app"] = "Terminal"
    assert asyncio.run(s.insert_answer("hello")) is None
    errors = s.ws.of_kind("error")
    assert errors and errors[-1]["data"]["code"] == "insert", s.ws.sent


def test_reading_the_element_table_with_no_frame_keeps_the_old_one() -> None:
    s = session()
    s.local = True
    s.platform = "windows"
    s.refresh_elements()  # no frame yet: nothing is invented
    assert len(getattr(s.elements, "table", []) or []) == 0


# ----------------------------------------------------------------- the indicator


class Indicator:
    def __init__(self) -> None:
        self.fed: list[tuple[str, dict[str, Any]]] = []

    def feed(self, kind: str, **state: Any) -> None:
        self.fed.append((kind, state))


def test_an_indicator_that_cannot_be_built_does_not_take_the_session_with_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import drishti.indicator as indicator_pkg

    def explode(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("no display here")

    monkeypatch.setattr(indicator_pkg, "build", explode)
    s = session()
    s.enable_indicator()
    assert s.indicator is None
    s._feed_indicator("Working")  # nothing to feed, and nothing raised


def test_the_indicator_is_fed_the_state_word_it_understands() -> None:
    s = session()
    s.indicator = Indicator()
    s._feed_indicator("Working")
    s._feed_indicator("Listening")
    s._feed_indicator("something else")
    assert [state for _, state in s.indicator.fed] == [
        {"state": "acting"},
        {"state": "listening"},
        {"state": "idle"},
    ]


# --------------------------------------------------------- failing and closing


class Task:
    id = 7
    title = "open it"


def test_a_task_that_crashed_is_named_not_just_failed() -> None:
    """An unexpected exception becomes a sentence with the reason in it, because
    "Task failed" tells the person nothing they can act on."""
    s = session()
    asyncio.run(s.task_crashed(Task(), RuntimeError("the window went away")))
    errors = s.ws.of_kind("error")
    assert errors and errors[-1]["data"]["code"] == "task"
    assert "the window went away" in errors[-1]["data"]["message"]
    assert 7 in s.stopped


def test_stopping_a_live_take_that_never_started_says_nothing() -> None:
    s = session()
    asyncio.run(s.live_stop())
    assert s.live is None
    assert not s.ws.of_kind("live.state")


def test_closing_a_session_that_started_nothing_is_quiet() -> None:
    s = session()
    asyncio.run(s.close())
    assert s.ws.of_kind("error") == []


# ---------------------------------- the client's own "these pixels did not change"


def test_a_frame_the_client_says_matches_its_predecessor_extends_the_run() -> None:
    """The session keeps the client's answer as a run the brain can act on.

    Only the client sees the screen as it was captured, so only its answer may say the
    pixels have not moved. The run is what lets a line be posted on a machine slower
    than the staleness bound, so a session that dropped the answer would leave every
    slow machine refusing every line - which is the defect this run exists to fix.
    """
    s = session()
    from drishti.engine.types import Frame

    first = s.ring.push(Frame(jpeg=b"\xff\xd8\xff\xd9", width=10, height=6, t=10.0))
    send(s, "media.frame.meta", {"seq": first.seq, "unchanged": True})
    second = s.ring.push(Frame(jpeg=b"\xff\xd8\xff\xd9", width=10, height=6, t=11.0))
    send(s, "media.frame.meta", {"seq": second.seq, "unchanged": True})
    assert s.ring.held_still_at(10.0) == 11.0, "the client's answer never reached the ring"


def test_a_frame_that_changed_breaks_the_run() -> None:
    s = session()
    from drishti.engine.types import Frame

    first = s.ring.push(Frame(jpeg=b"\xff\xd8\xff\xd9", width=10, height=6, t=10.0))
    send(s, "media.frame.meta", {"seq": first.seq, "unchanged": True})
    moved = s.ring.push(Frame(jpeg=b"\xff\xd8\xff\xd9", width=10, height=6, t=11.0))
    send(s, "media.frame.meta", {"seq": moved.seq, "unchanged": False})
    assert s.ring.held_still_at(10.0) is None


def test_a_frame_that_says_nothing_about_the_pixels_breaks_the_run() -> None:
    """Nobody saying is not the screen holding still."""
    s = session()
    from drishti.engine.types import Frame

    first = s.ring.push(Frame(jpeg=b"\xff\xd8\xff\xd9", width=10, height=6, t=10.0))
    send(s, "media.frame.meta", {"seq": first.seq, "unchanged": True})
    quiet = s.ring.push(Frame(jpeg=b"\xff\xd8\xff\xd9", width=10, height=6, t=11.0))
    send(s, "media.frame.meta", {"seq": quiet.seq})
    assert s.ring.held_still_at(10.0) is None, "a silent frame was read as a match"
