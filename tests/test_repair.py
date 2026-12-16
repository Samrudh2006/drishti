"""Self-repair: another route, a verified retry, and a correction it makes unasked."""

from __future__ import annotations

import pytest

from drishti.repair import (
    ROUTES,
    Correction,
    Failure,
    Fix,
    Outcome,
    Recover,
    classify,
    diagnose,
    explain_failure,
    wrong_track_started,
    wrong_window_typed,
)


class Fake:
    """A fake screen: each route either fails with a given error or works."""

    def __init__(self, results: dict[str, Outcome], *, verified: bool = True) -> None:
        self.results = results
        self.calls: list[tuple[str, str]] = []
        self.verified = verified

    def execute(self, step: str, route: str) -> Outcome:
        self.calls.append((step, route))
        return self.results.get(route, Outcome(False, "no such element: Save"))

    def verify(self, step: str) -> bool:
        return self.verified


# -- reading the error ------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        ("no such element: Save", "missing"),
        ("element is stale", "stale"),
        ("the window is not foreground", "focus"),
        ("timed out waiting for the dialog", "slow"),
        ("Access denied: needs elevation", "blocked"),
        ("not supported on this element", "unsupported"),
        ("something odd", "unknown"),
    ],
)
def test_an_error_is_classified_with_a_reason(error: str, kind: str) -> None:
    got, why = classify(error)
    assert got == kind
    assert why


def test_an_unknown_error_is_not_guessed_and_still_tries_the_next_route() -> None:
    diagnosis = diagnose(Failure("click Save", "uia", "something odd"))
    assert diagnosis.kind == "unknown"
    assert diagnosis.retryable
    assert diagnosis.next_route == "cdp"


def test_a_permission_refusal_is_not_retried_through_other_routes() -> None:
    diagnosis = diagnose(Failure("write to C:/Windows", "window", "Access denied"))
    assert not diagnosis.retryable
    assert diagnosis.next_route == ""


def test_the_ladder_ends_at_the_pixels_and_then_stops() -> None:
    assert ROUTES[-1] == "pixels"
    assert diagnose(Failure("click Save", "pixels", "not found")).retryable is False


# -- recovery ---------------------------------------------------------------


def test_the_first_route_working_is_one_attempt() -> None:
    screen = Fake({"window": Outcome(True)})
    result = Recover(screen.execute, screen.verify).run("click Save")
    assert result.ok and not result.recovered
    assert screen.calls == [("click Save", "window")]
    assert result.said == "click Save: done via the app's own command."


def test_a_missing_element_is_retried_on_the_next_route() -> None:
    screen = Fake({"uia": Outcome(True)})
    result = Recover(screen.execute, screen.verify).run("click Save")
    assert result.ok
    assert [route for _, route in screen.calls] == ["window", "uia"]
    assert "after 1 failed attempt" in result.said


def test_a_route_that_reports_success_without_changing_anything_is_a_failure() -> None:
    """The media rule again: no claim without a check."""
    screen = Fake({"window": Outcome(True), "uia": Outcome(True)}, verified=False)
    result = Recover(screen.execute, screen.verify).run("click Save")
    assert not result.ok
    assert "reported success but the screen did not change" in result.said
    assert [route for _, route in screen.calls] == list(ROUTES)


def test_when_every_route_fails_it_names_the_step_the_routes_and_the_errors() -> None:
    screen = Fake({})
    result = Recover(screen.execute, screen.verify).run("click Save")
    assert not result.ok
    assert result.said.startswith("I could not do this: click Save.")
    for route_name in ("the app's own command", "the accessibility tree", "the browser's protocol"):
        assert route_name in result.said
    assert "Nothing else was changed." in result.said


def test_a_blocked_step_stops_immediately_instead_of_trying_four_routes() -> None:
    screen = Fake({"window": Outcome(False, "Access denied, needs elevation"),
                   "uia": Outcome(True)})
    result = Recover(screen.execute, screen.verify).run("write to C:/Windows")
    assert not result.ok
    assert [route for _, route in screen.calls] == ["window"]


def test_a_slow_element_gets_another_route_not_an_endless_wait() -> None:
    screen = Fake({"window": Outcome(False, "timed out waiting for the dialog"), "uia": Outcome(True)})
    result = Recover(screen.execute, screen.verify).run("open the dialog")
    assert result.ok
    assert screen.calls[-1][1] == "uia"


def test_the_attempt_count_is_capped() -> None:
    screen = Fake({})
    Recover(screen.execute, screen.verify, max_attempts=2).run("click Save")
    assert len(screen.calls) == 2


# -- corrections ------------------------------------------------------------


def test_text_typed_into_the_wrong_window_is_removed_then_retyped() -> None:
    correction = wrong_window_typed("hello", wrong="Notepad", right="Chrome")
    assert correction.undo == ("focus Notepad", "select all", "delete")
    assert correction.redo == ("focus Chrome", "type 'hello'")
    assert "undo: focus Notepad" in correction.render()


def test_the_wrong_track_is_stopped_before_the_right_one_starts() -> None:
    correction = wrong_track_started("Tum Hi Ho", "Kesariya", app="Spotify")
    assert correction.undo == ("stop playback",)
    assert correction.redo[0].startswith("search in Spotify")
    assert correction.render().index("undo") < correction.render().index("do:")


class FakeScreen:
    """A fake that remembers what it was asked to do, and can fail a step."""

    def __init__(self, *, fail_on: str = "", verified: bool = True) -> None:
        self.done: list[str] = []
        self.fail_on = fail_on
        self.verified = verified

    def perform(self, step: str) -> Outcome:
        if step == self.fail_on:
            return Outcome(False, "no such element")
        self.done.append(step)
        return Outcome(True)

    def verify(self, correction: Correction) -> bool:
        return self.verified


def test_a_correction_undoes_first_and_then_does_it_right() -> None:
    screen = FakeScreen()
    result = Fix(screen.perform, screen.verify).apply(wrong_window_typed("hello", wrong="Notepad", right="Chrome"))
    assert result.ok
    assert screen.done == ["focus Notepad", "select all", "delete", "focus Chrome", "type 'hello'"]
    assert result.said.startswith("Fixed:")


def test_a_failed_undo_stops_instead_of_redoing_on_top_of_the_mistake() -> None:
    screen = FakeScreen(fail_on="delete")
    result = Fix(screen.perform, screen.verify).apply(wrong_window_typed("hello", wrong="Notepad", right="Chrome"))
    assert not result.ok
    assert screen.done == ["focus Notepad", "select all"]
    assert "rather than leaving it half corrected" in result.said


def test_a_failed_redo_says_the_mistake_is_undone_but_the_right_one_is_not() -> None:
    screen = FakeScreen(fail_on="type 'hello'")
    result = Fix(screen.perform, screen.verify).apply(wrong_window_typed("hello", wrong="Notepad", right="Chrome"))
    assert not result.ok
    assert "is undone; the right one is not done" in result.said


def test_a_correction_that_does_not_look_right_is_not_called_fixed() -> None:
    screen = FakeScreen(verified=False)
    result = Fix(screen.perform, screen.verify).apply(wrong_track_started("Tum Hi Ho", "Kesariya"))
    assert not result.ok
    assert "not calling it fixed" in result.said


def test_a_failure_explained_is_one_line_plus_the_reason() -> None:
    said = explain_failure(Failure("click Save", "uia", "no such element: Save"))
    assert said.startswith("click Save failed via the accessibility tree: no such element: Save")
    assert "missing" in said
