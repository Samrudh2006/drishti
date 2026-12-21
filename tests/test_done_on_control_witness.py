"""A done turn whose effect the application itself confirmed is not refused for pixels.

The gate this replaces asked two questions of every done turn: did a frame change since the
action, and does a vision model think the newest frame shows the claimed effect. Both are
pictures. A field that was read back holding the text, or a control whose own state changed,
is what the application says about itself - stronger evidence than a probability about a
screenshot - and until now the gate ignored it, so a task that did the work ended
`unverified`.

What must not change: a step with no control evidence, no screen change and no verdict is
still unverified and still says so. This file pins both halves, including the sentence the
person reads when nothing could be read back at all.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from drishti.brain.loop import Brain
from drishti.engine.adapter import OurBrain
from drishti.engine.decide import Decision
from drishti.engine.loop import Outcome


def satisfied(no_change: bool, witness: str) -> tuple[bool, str]:
    return Brain._effect_satisfied(no_change, witness)


def test_a_control_witness_satisfies_the_effect_the_screen_could_not_show() -> None:
    ok, why = satisfied(True, "the control changed afterwards")
    assert ok is True, why
    assert "the control changed afterwards" in why, why


def test_a_witness_can_raise_a_done_the_screen_would_have_refused() -> None:
    ok, why = satisfied(True, "the field shows the text")
    assert ok is True, why
    assert "field" in why, why


def test_without_a_witness_a_still_screen_still_refuses_the_done() -> None:
    """THE GUARD: unverified stays reachable. No control evidence, no change, no done."""
    ok, why = satisfied(True, "")
    assert ok is False, "a done with no evidence at all was accepted"
    assert why == "no visible change after the last action", why


def test_a_screen_that_changed_is_still_the_ordinary_path() -> None:
    ok, why = satisfied(False, "")
    assert ok is True
    assert why == "", why


def test_a_witness_does_not_turn_a_failed_line_into_a_success() -> None:
    """A line that errored clears the witness: the last thing that proved nothing wins."""
    brain = object.__new__(Brain)
    brain._last_witness = "the field shows the text"
    brain._last_detail = ""
    # The rule lives at the dispatch site; this asserts the sentence it produces is not
    # itself treated as evidence by the effect question.
    assert satisfied(True, "")[0] is False


def an_element_brain(states: list[Any]) -> OurBrain:
    brain = object.__new__(OurBrain)
    seen = {"states": list(states)}

    def element_state(element: int) -> Any:
        return seen["states"].pop(0) if seen["states"] else None

    brain._element_state = element_state
    return brain


def test_a_press_whose_control_could_not_be_read_has_no_witness() -> None:
    """THE MUTATION GUARD: `_after_press` may not claim a witness it did not read."""
    brain = an_element_brain([{"title": "Press me"}, None])
    sent = Outcome(True, sent=True, detail="sent el_press #1")
    outcome = brain._after_press(Decision(verb="click", element=1, raw="click #1"), sent, {"title": "Press me"})

    assert outcome.witness == "", f"a control that could not be read back produced a witness: {outcome.witness!r}"
    assert outcome.verified is False, "an unreadable control was reported as verified"


def test_a_press_whose_control_changed_carries_a_witness() -> None:
    brain = an_element_brain([{"title": "pressed 1"}])
    sent = Outcome(True, sent=True, detail="sent el_press #1")
    outcome = brain._after_press(Decision(verb="click", element=1, raw="click #1"), sent, {"title": "Press me"})

    assert outcome.witness == "the control changed afterwards", outcome.witness
    assert outcome.verified is True


def test_a_typed_line_read_back_carries_a_witness_and_an_unreadable_one_does_not() -> None:
    brain = object.__new__(OurBrain)
    brain._outcome = lambda result, detail: Outcome(True, sent=True, detail=detail)
    brain._how = lambda result, sentence: sentence

    decision = Decision(verb="type", text="hello", raw='type "hello"')
    good = brain._outcome_typed(
        SimpleNamespace(error=None, shown="hello", observed={"read_back": "match"}), decision, "sent type"
    )
    assert good.witness == "the field shows the text", good.witness

    bad = brain._outcome_typed(
        SimpleNamespace(error=None, shown=None, observed={"read_back": "unreadable"}), decision, "sent type"
    )
    assert bad.witness == "", f"an unreadable field produced a witness: {bad.witness!r}"


def test_the_unverified_sentence_says_what_was_posted_and_what_could_not_be_read() -> None:
    brain = object.__new__(Brain)
    brain._last_detail = "posted to notepad.exe (pid 824) [Edit]; no pointer moved, no focus taken"
    text = brain._unverified_summary("I typed the line")

    assert text.startswith("I typed the line"), text
    assert "posted to notepad.exe (pid 824) [edit]" in text.lower(), text
    assert "could not read it back on this window" in text, text


def test_the_unverified_sentence_is_unchanged_when_nothing_was_posted() -> None:
    brain = object.__new__(Brain)
    brain._last_detail = "sent click 122 82"
    assert brain._unverified_summary("I clicked the switch") == "I clicked the switch"


def test_the_press_check_asks_for_a_fresh_read_before_it_compares() -> None:
    """THE MUTATION GUARD: a table that is never walked again is not a second read.

    `_element_state` reads `elements.latest`, and that is replaced only when the client
    sends another table. Here the control answers "the same" until the brain asks for a
    fresh read - which is what the real session does - so a check that never asks reads
    one value twice and reports it as evidence.
    """
    brain = object.__new__(OurBrain)
    asked: list[str] = []
    state = {"title": "Press me"}

    def element_state(element: int) -> Any:
        return dict(state)

    def reread() -> None:
        asked.append("read")
        state["title"] = "pressed 1"

    brain._element_state = element_state
    brain.reread_elements = reread
    sent = Outcome(True, sent=True, detail="sent el_press #1")
    outcome = brain._after_press(Decision(verb="click", element=1, raw="click #1"), sent, {"title": "Press me"})

    assert asked == ["read"], "the press check compared without asking for a fresh table"
    assert outcome.witness == "the control changed afterwards", outcome.witness


def test_the_press_check_waits_at_least_one_capture_interval() -> None:
    """A wait shorter than the capture cadence finishes before the picture exists."""
    from drishti.engine.adapter import CLIENT_CAPTURE_INTERVAL_S, PRESS_AFTER_WAIT_S

    assert PRESS_AFTER_WAIT_S >= CLIENT_CAPTURE_INTERVAL_S, (
        f"the press check waits {PRESS_AFTER_WAIT_S}s while the client photographs every "
        f"{CLIENT_CAPTURE_INTERVAL_S}s, so it can answer before the frame that would show it"
    )


def test_the_done_window_is_at_least_two_capture_intervals() -> None:
    """One frame and no margin is a refused done with no fault anywhere in the product."""
    from drishti.engine.adapter import CLIENT_CAPTURE_INTERVAL_S, done_window_s

    assert done_window_s(1.5) >= 2.0 * CLIENT_CAPTURE_INTERVAL_S, (
        f"the done gate waits {done_window_s(1.5)}s while the client photographs every "
        f"{CLIENT_CAPTURE_INTERVAL_S}s: that is one frame and no margin for phase"
    )
    assert done_window_s(None) >= 2.0 * CLIENT_CAPTURE_INTERVAL_S
    assert done_window_s(9.0) == 9.0, "a configured wait longer than the floor was shortened"


def test_the_done_check_asks_for_a_fresh_read_before_it_judges() -> None:
    """THE MUTATION GUARD for the done check: a cached table is not a second read.

    The searching frame ended "done with an unverified screen" with the page on screen
    (run 50695301878, job 156431591722): the loop re-read the frame every quarter second
    for its whole window, and every verdict compared the table it started with to the
    table it started with. `elements.latest` is replaced only when the client sends
    another, so a check that never asks reads one value twice and calls it evidence -
    exactly the defect the press check above was given its fresh read for.
    """
    from types import SimpleNamespace

    brain = object.__new__(OurBrain)
    asked: list[str] = []
    # The shape the store really hands over: a table object whose `elements` is the
    # number -> row mapping, wrapped in `latest`.
    table = SimpleNamespace(elements={1: {"role": "button", "title": "Save"}})
    brain.elements = SimpleNamespace(latest=table)

    def reread() -> None:
        asked.append("read")
        # The page arrived: a control that was not in the table before.
        brain.elements.latest = SimpleNamespace(
            elements={1: {"role": "button", "title": "Save"}, 2: {"role": "link", "title": "More information"}}
        )

    brain.reread_elements = reread
    verdict = brain._done_verdict("open the page")

    score = verdict("opened the page in Chrome")

    assert asked == ["read"], "the done check judged without asking for a fresh table"
    assert score == 1.0, f"a control that appeared did not settle the claim: {score}"
