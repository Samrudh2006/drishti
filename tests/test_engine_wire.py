"""The client's command protocol: ids, stop checks, staleness, acknowledgements."""

from __future__ import annotations

from drishti.engine.wire import Ack, CommandIds, Wire, command_id, post_all


def test_ids_are_sequential_and_shaped_the_way_the_client_parses() -> None:
    ids = CommandIds()
    assert ids.next() == "c_000000000001"
    assert ids.next() == "c_000000000002"
    assert command_id(7) == "c_000000000007"


def test_a_line_gets_an_id_and_is_tracked_until_the_client_answers() -> None:
    wire = Wire(sink=object())
    sent, cmd_id = wire.post("click 10 20")
    assert sent and cmd_id == "c_000000000001"
    assert wire.unanswered() == ["c_000000000001"]
    assert wire.resolve(Ack(cmd_id, ok=True))
    assert wire.unanswered() == []


def test_a_stop_is_checked_before_anything_is_posted() -> None:
    wire = Wire(sink=object(), stopping=lambda: True)
    sent, reason = wire.post("click 10 20")
    assert not sent and "stopped" in reason
    assert wire.posted == []


def test_a_frame_that_is_too_old_is_refused_rather_than_clicking_a_moved_target() -> None:
    wire = Wire(sink=object(), stale_after_ms=2000)
    sent, reason = wire.post("click 10 20", frame_age_ms=2500)
    assert not sent and "may have moved" in reason
    assert wire.posted == []


def test_a_fresh_frame_is_posted() -> None:
    wire = Wire(sink=object())
    sent, _ = wire.post("click 10 20", frame_age_ms=100)
    assert sent


def test_an_answer_for_an_unknown_id_is_ignored() -> None:
    wire = Wire(sink=object())
    assert not wire.resolve(Ack("c_000000000099", ok=True))
    assert not wire.resolve(Ack("c_000000000099", ok=False))


def test_a_failed_answer_is_reported_as_not_ok() -> None:
    wire = Wire(sink=object())
    _, cmd_id = wire.post("click 10 20")
    assert wire.resolve(Ack(cmd_id, ok=False, error="stale_target")) is False
    assert wire.unanswered() == []


def test_a_turn_stops_at_the_first_line_that_cannot_be_sent() -> None:
    stop = {"value": False}
    wire = Wire(sink=object(), stopping=lambda: stop["value"])
    results = post_all(wire, ["click 1 1", "click 2 2"])
    assert [sent for sent, _ in results] == [True, True]
    stop["value"] = True
    results = post_all(wire, ["click 3 3", "click 4 4"])
    assert [sent for sent, _ in results] == [False], "the rest of the turn is not posted after a stop"


def test_the_id_is_put_on_the_session_the_sink_belongs_to() -> None:
    class Session:
        cmd_id = ""

    class Sink:
        s = Session()

    sink = Sink()
    wire = Wire(sink=sink)
    wire.post("click 10 20")
    assert sink.s.cmd_id == "c_000000000001"
