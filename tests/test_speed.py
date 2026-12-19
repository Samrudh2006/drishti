"""The speed scorecard: named clocks, and a guardrail on the numbers.

The clocks are the easy part. What is worth testing is the refusal: a published
number cannot come from a run that did not happen or lost its clock.
"""

from __future__ import annotations

import json

import pytest

from drishti.speed import CLOCKS, Run, Unpublishable, check, compare, rows, summary, table


def run(run_id: str = "r1", *, scenario: str = "one click", **overrides: float) -> Run:
    marks = {
        "asked": 0.0,
        "started": 0.4,
        "pointed": 0.5,
        "posted": 0.7,
        "changed": 1.1,
        "heard": 0.9,
        "ended": 1.5,
    }
    marks.update(overrides)
    return Run(run_id=run_id, scenario=scenario, marks=marks)


def test_the_six_clocks_are_the_gaps_they_name() -> None:
    clocks = run().clocks()
    assert tuple(clocks) == CLOCKS
    assert clocks["endpoint"] == 400.0
    assert clocks["pointer"] == 100.0
    assert clocks["action"] == 200.0
    assert clocks["feedback"] == 400.0
    assert clocks["answer"] == 200.0
    assert clocks["done"] == 1500.0


def test_a_good_run_publishes() -> None:
    assert check([run()]) == []
    assert summary([run()])["endpoint"]["mean_ms"] == 400.0


# -- the guardrail -------------------------------------------------------------


def test_no_run_is_not_a_measurement() -> None:
    assert check([]) == ["no run was measured"]
    with pytest.raises(Unpublishable):
        summary([])


def test_a_planned_run_did_nothing_to_measure() -> None:
    planned = run()
    planned.planned = True
    assert "planned" in check([planned])[0]
    with pytest.raises(Unpublishable):
        summary([planned])


def test_the_same_run_counted_twice_is_refused() -> None:
    reasons = check([run("r1"), run("r1")])
    assert any("twice" in reason for reason in reasons), reasons


def test_an_endpoint_that_did_not_answer_is_not_a_measurement_of_it() -> None:
    failed = run()
    failed.outcome = "timeout"
    assert any("did not answer" in reason for reason in check([failed]))


def test_a_missing_clock_is_not_a_zero() -> None:
    missing = run(heard=None)  # type: ignore[arg-type]
    missing.marks.pop("heard")
    assert any("answer clock has no marks" in reason for reason in check([missing]))


def test_a_clock_that_runs_backwards_is_refused() -> None:
    backwards = run(posted=0.1)
    assert any("backwards" in reason for reason in check([backwards]))


def test_a_clock_that_is_not_a_number_is_refused() -> None:
    broken = run()
    broken.marks["started"] = float("nan")
    assert any("not a number" in reason for reason in check([broken]))


def test_every_reason_is_reported_not_only_the_first() -> None:
    planned = run("a")
    planned.planned = True
    failed = run("b")
    failed.outcome = "error"
    assert len(check([planned, failed])) == 2


# -- before and after ----------------------------------------------------------


def test_a_change_is_a_difference_between_two_runs_of_one_scenario() -> None:
    before = [run("a", started=0.9, pointed=1.0, posted=1.2, changed=1.6, heard=1.4, ended=2.0)]
    after = [run("b", started=0.4)]
    delta = compare(after, before)
    assert delta["endpoint"] == {"before_ms": 900.0, "after_ms": 400.0, "delta_ms": -500.0}


def test_two_scenarios_are_not_compared() -> None:
    with pytest.raises(Unpublishable):
        compare([run("a", scenario="one click")], [run("b", scenario="a form")])


def test_the_scorecard_prints_a_dash_where_there_is_no_before() -> None:
    printed = table(rows([run()]))
    assert "endpoint" in printed and "done" in printed
    assert "-" in printed


def test_the_scorecard_prints_the_change() -> None:
    slower = run("a", started=0.9, pointed=1.0, posted=1.2, changed=1.6, heard=1.4, ended=2.0)
    printed = table(compare([run("b", started=0.4)], [slower]))
    assert "-500" in printed, printed


def test_a_scorecard_of_nothing_says_so() -> None:
    assert table({}) == "no clocks measured"


def test_a_run_round_trips_through_the_file(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from drishti.speed import load, save

    path = tmp_path / "runs.json"
    save([run("r1")], path)
    again = load(path)
    assert again[0].run_id == "r1"
    assert again[0].clocks() == run("r1").clocks()
    assert json.loads(path.read_text(encoding="utf-8"))["runs"][0]["marks"]["posted"] == 0.7
