"""The spoken turn's clock: the marks, the segments, and what it refuses to publish."""

from __future__ import annotations

import json
import math

import pytest

from drishti import spoken


def a_turn(**over: object) -> spoken.Turn:
    turn = spoken.Turn(lane="planned", style="english", recogniser="whisper:small", model="llamacpp:qwen2.5-0.5b")
    marks = {
        "heard_end": 100.000,
        "recognised": 100.400,
        "routed": 100.410,
        "asked": 100.450,
        "planned": 101.250,
        "sent": 101.252,
        "executed": 101.255,
    }
    marks.update(over)
    for name, at in marks.items():
        if at is not None:
            turn.mark(name, float(at))
    return turn


def test_the_segments_are_the_gaps_between_the_marks_and_add_up_to_the_total() -> None:
    turn = a_turn()
    segments = turn.segments()
    assert segments["recognition"] == pytest.approx(400.0)
    assert segments["gate"] == pytest.approx(10.0)
    assert segments["context"] == pytest.approx(40.0)
    assert segments["planning"] == pytest.approx(800.0)
    assert segments["dispatch"] == pytest.approx(2.0)
    assert segments["transport"] == pytest.approx(3.0)
    assert turn.total() == pytest.approx(1255.0)
    assert turn.other() == pytest.approx(0.0)


def test_the_first_mark_of_a_name_wins_so_a_second_line_cannot_move_it() -> None:
    turn = a_turn()
    turn.mark("executed", 999.0)
    assert turn.marks["executed"] == pytest.approx(101.255)


def test_a_turn_that_reached_no_action_is_refused_rather_than_published() -> None:
    turn = a_turn(executed=None)
    assert "no executed mark" in turn.problem()


def test_a_turn_that_stopped_for_a_confirmation_is_refused() -> None:
    turn = a_turn()
    turn.confirmed = True
    assert "confirmation" in turn.problem()


def test_a_total_that_runs_backwards_is_refused() -> None:
    # Two ends on two different clocks look exactly like this.
    turn = a_turn(executed=99.0)
    assert "backwards" in turn.problem()


def test_a_turn_with_no_speech_is_recorded_with_its_reason() -> None:
    turn = a_turn(recognised=None, routed=None, asked=None, planned=None, sent=None, executed=None)
    turn.outcome = "no speech in the recording"
    record = turn.record()
    assert record["outcome"] == "no speech in the recording"
    assert record["problem"]
    with pytest.raises(ValueError):
        spoken.summary([turn])


def test_the_summary_refuses_a_set_where_one_turn_cannot_be_published() -> None:
    good = a_turn()
    bad = a_turn(executed=None)
    assert spoken.summary([good])["total"]["n"] == 1.0
    with pytest.raises(ValueError):
        spoken.summary([good, bad])


def test_the_summary_keeps_the_turns_that_pass_and_counts_them() -> None:
    turns = [a_turn() for _ in range(4)]
    rows = spoken.summary(turns)
    assert rows["total"]["n"] == 4.0
    assert rows["planning"]["p50"] == pytest.approx(800.0)
    assert "segment" in spoken.table(rows)


def test_the_log_writes_one_json_line_per_turn_and_reads_it_back(tmp_path) -> None:
    path = tmp_path / "turns.jsonl"
    log = spoken.Log(path)
    log.add(a_turn())
    written = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(written) == 1
    assert written[0]["kind"] == "spoken_turn"
    assert written[0]["total_ms"] == pytest.approx(1255.0)
    back = spoken.load(path)
    assert back[0].total() == pytest.approx(1255.0)
    assert back[0].lane == "planned"


def test_the_log_also_hands_the_turn_to_the_session_log() -> None:
    seen: list[tuple[str, dict]] = []
    log = spoken.Log(None, write=lambda kind, **data: seen.append((kind, data)))
    log.add(a_turn())
    assert seen and seen[0][0] == "spoken_turn"
    assert seen[0][1]["total_ms"] == pytest.approx(1255.0)


def test_an_instant_turn_has_no_planning_segment_and_says_so_without_inventing_one() -> None:
    turn = spoken.Turn(lane="instant")
    for name, at in (("heard_end", 10.0), ("recognised", 10.3), ("routed", 10.31), ("asked", 10.31),
                     ("planned", 10.31), ("sent", 10.312), ("executed", 10.315)):
        turn.mark(name, at)
    segments = turn.segments()
    assert segments["planning"] == pytest.approx(0.0)
    assert segments["context"] == pytest.approx(0.0)
    assert turn.total() == pytest.approx(315.0)
    assert turn.other() == pytest.approx(0.0)


def test_every_segment_is_a_gap_between_two_named_marks() -> None:
    for _name, (start, end) in spoken.SPANS.items():
        assert start in spoken.MARKS
        assert end in spoken.MARKS
        assert spoken.MARKS.index(start) < spoken.MARKS.index(end)
    assert set(spoken.SEGMENTS) == set(spoken.SPANS)


def test_a_missing_mark_is_a_missing_segment_not_a_zero() -> None:
    turn = a_turn(asked=None, planned=None)
    segments = turn.segments()
    assert segments["context"] is None
    assert segments["planning"] is None
    assert math.isclose(turn.other() or 0.0, 0.0 + (turn.total() or 0.0) - sum(
        v for v in segments.values() if v is not None
    ))
