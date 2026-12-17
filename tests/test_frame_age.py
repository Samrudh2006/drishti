"""A frame's age, and which frames may be the evidence for an action.

The two questions this file pins are the ones a screenshot agent gets wrong in a
way nobody notices until it clicks the wrong thing:

* a frame that arrived just now may have been captured before the click it is
  being used to check, because the capture side queues pictures;
* a frame captured before an action cannot show what that action did.

So the tests are about the capture time winning over the arrival time, and about
a pre-action frame being refused as evidence even when it is the newest thing the
brain has.
"""

from __future__ import annotations

from drishti.engine.frameage import age_ms, can_verify, captured_s, staleness, verified_s
from drishti.engine.gate import Frame
from drishti.engine.wire import Wire


def frame(taken: float, *, width: int = 800, height: int = 600) -> Frame:
    """A frame the client captured at `taken` on the session clock."""
    return Frame(width=width, height=height, t=taken, meta={"windows": 1, "changed_rect": [0, 0, 100, 100]})


class Sink:
    def __init__(self) -> None:
        self.posted: list[str] = []

    def post(self, decision: object) -> None:
        self.posted.append(str(decision))


# -- age -----------------------------------------------------------------------


def test_the_age_comes_from_the_capture_time_not_from_when_it_arrived() -> None:
    """A frame Windows had queued before the click is old, however new it looks."""
    queued = frame(10.0)
    # It arrives at 13.0 s: the brain only sees it now, the pixels are from 10.0 s.
    assert age_ms(queued, 13.0) == 3000.0
    assert staleness(queued, 13.0).stale is True


def test_a_fresh_frame_is_not_stale() -> None:
    assert age_ms(frame(12.5), 13.0) == 500.0
    assert staleness(frame(12.5), 13.0).stale is False


def test_a_frame_from_the_future_is_zero_rather_than_negative() -> None:
    """Two clocks that disagree must not pass a staleness check by going backwards."""
    assert age_ms(frame(14.0), 13.0) == 0.0
    assert staleness(frame(14.0), 13.0).stale is False


def test_a_frame_with_no_capture_time_has_no_age() -> None:
    bare = Frame(width=800, height=600)
    assert captured_s(bare) is None
    assert age_ms(bare, 13.0) is None
    found = staleness(bare, 13.0)
    assert found.age_ms is None and found.stale is False, "no clock is not the same as an old clock"


def test_the_stale_sentence_names_the_age_and_what_it_means() -> None:
    found = staleness(frame(10.0), 13.4)
    assert found.stale is True
    assert "3.4 s old" in found.detail, found.detail
    assert "target may have moved" in found.detail, found.detail


# -- evidence ------------------------------------------------------------------


def test_a_frame_captured_before_the_action_cannot_verify_it() -> None:
    """The newest frame the brain holds is not evidence for a click it predates."""
    before = frame(9.9)
    allowed, why = can_verify(before, 10.0)
    assert allowed is False
    assert "before the action" in why, why


def test_a_frame_captured_after_the_action_may_verify_it() -> None:
    allowed, why = can_verify(frame(10.4), 10.0)
    assert allowed is True, why


def test_a_frame_with_no_capture_time_is_never_evidence() -> None:
    allowed, why = can_verify(Frame(width=800, height=600), 10.0)
    assert allowed is False
    assert "no capture time" in why, why


# -- the wire ------------------------------------------------------------------


def test_the_wire_refuses_a_line_whose_frame_is_older_than_its_bound() -> None:
    """A caller that hands over the frame gets the staleness rule for free."""
    sink = Sink()
    wire = Wire(sink=sink, stale_after_ms=2000, now=lambda: 13.0)
    sent, reason = wire.post("click 10 20", frame(9.0))
    assert sent is False
    assert "old" in reason and "target may have moved" in reason, reason
    assert sink.posted == [], "nothing was posted from a stale frame"


def test_the_wire_posts_from_a_fresh_frame() -> None:
    sink = Sink()
    wire = Wire(sink=sink, stale_after_ms=2000, now=lambda: 13.0)
    sent, cmd_id = wire.post("click 10 20", frame(12.8))
    assert sent is True
    assert wire.posted == [cmd_id], "the line was given an id, so it went to the client"
    assert wire.unanswered() == [cmd_id]


def test_a_caller_that_measures_the_age_itself_still_wins() -> None:
    """The old call shape keeps its meaning: the age passed in is the age used."""
    wire = Wire(sink=Sink(), stale_after_ms=2000, now=lambda: 13.0)
    assert wire.post("click 1 1", frame(13.0), frame_age_ms=2500)[0] is False
    assert wire.post("click 1 1", frame(13.0), frame_age_ms=100)[0] is True


# -- a still screen is not an old screen --------------------------------------


def held_frame(taken: float, *, verified: float | None) -> Frame:
    """A frame the change gate kept, and the last look that found it still right."""
    meta: dict[str, object] = {"windows": 1}
    if verified is not None:
        meta["verified_t"] = verified
    return Frame(width=800, height=600, t=taken, meta=meta)


def test_a_screen_that_has_not_moved_is_measured_from_the_last_look() -> None:
    """The gate keeps one frame while the screen holds still, and keeps checking it.

    Measured from the capture time alone, a still screen ages without limit and
    every coordinate line read from it is refused - on a Windows runner that was
    the click at 2.2 s and 2.7 s old, and on his laptop it is a click on a window
    that has not moved in three seconds.
    """
    still = held_frame(1.0, verified=12.9)
    assert verified_s(still) == 12.9
    assert round(age_ms(still, 13.0, verified=verified_s(still)) or -1.0) == 100
    found = staleness(still, 13.0, verified=verified_s(still))
    assert found.stale is False, found.detail


def test_a_capture_that_stopped_looking_is_still_refused() -> None:
    """No look since 9.0 s means nobody has checked the screen, whatever the pixels say."""
    unchecked = held_frame(1.0, verified=9.0)
    found = staleness(unchecked, 13.0, verified=verified_s(unchecked))
    assert found.stale is True
    assert "4.0 s old" in found.detail, found.detail


def test_a_frame_with_no_verification_keeps_its_capture_age() -> None:
    """A client that never says it looked is judged by the capture time, as before."""
    unverified = held_frame(10.0, verified=None)
    assert verified_s(unverified) is None
    assert age_ms(unverified, 13.0, verified=verified_s(unverified)) == 3000.0
    assert staleness(unverified, 13.0).stale is True


def test_a_verification_before_the_capture_does_not_make_a_frame_younger() -> None:
    """The later of the two times is the age: a stale stamp cannot hide an old picture."""
    odd = held_frame(12.0, verified=9.0)
    assert age_ms(odd, 13.0, verified=verified_s(odd)) == 1000.0
