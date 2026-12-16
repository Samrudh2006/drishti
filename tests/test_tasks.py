from __future__ import annotations

from drishti.tasks import TaskOutcome, run_all, split_tasks, summarize


def test_single_instruction_stays_single() -> None:
    assert split_tasks("click the Save button") == ["click the Save button"]
    assert split_tasks("search for rock and roll") == ["search for rock and roll"]
    assert split_tasks("click the next button") == ["click the next button"]
    assert split_tasks("open chrome and edge") == ["open chrome and edge"]


def test_sequencers_split_in_order() -> None:
    assert split_tasks("open chrome then search for flights") == ["open chrome", "search for flights"]
    assert split_tasks("open chrome, then search for flights, and then email me") == [
        "open chrome",
        "search for flights",
        "email me",
    ]
    assert split_tasks("open settings; close it") == ["open settings", "close it"]
    assert split_tasks("open chrome also open spotify") == ["open chrome", "open spotify"]


def test_two_imperatives_joined_by_and_split() -> None:
    assert split_tasks("open chrome and search for flights") == ["open chrome", "search for flights"]
    assert split_tasks("type hello and press enter") == ["type hello", "press enter"]


def test_numbered_list_and_sentences() -> None:
    assert split_tasks("1. open settings 2. turn on dark mode") == ["open settings", "turn on dark mode"]
    assert split_tasks("Open settings. Turn on dark mode. Close settings.") == [
        "Open settings",
        "Turn on dark mode",
        "Close settings",
    ]
    assert split_tasks("Open Chrome. Then go to youtube") == ["Open Chrome", "go to youtube"]


def test_empty_and_cap() -> None:
    assert split_tasks("") == []
    assert split_tasks("   ") == []
    many = " then ".join(f"open app{i}" for i in range(9))
    assert len(split_tasks(many)) == 6


def test_run_all_continues_after_failure() -> None:
    seen: list[str] = []

    def run_one(goal: str) -> dict[str, object]:
        seen.append(goal)
        if goal == "b":
            return {"ok": False, "summary": "no window", "reason": "no window", "steps": 1}
        return {"ok": True, "summary": f"did {goal}", "steps": 2}

    outcomes = run_all(["a", "b", "c"], run_one)
    assert seen == ["a", "b", "c"]
    assert [item.ok for item in outcomes] == [True, False, True]
    assert outcomes[1].reason == "no window"


def test_run_all_survives_an_exception() -> None:
    def run_one(goal: str) -> dict[str, object]:
        raise RuntimeError("model down")

    outcomes = run_all(["a"], run_one)
    assert len(outcomes) == 1
    assert outcomes[0].ok is False
    assert "model down" in outcomes[0].summary


def test_run_all_reports_progress() -> None:
    started: list[tuple[int, int, str]] = []
    finished: list[str] = []
    run_all(
        ["a", "b"],
        lambda goal: {"ok": True, "summary": goal},
        on_start=lambda index, total, task: started.append((index, total, task)),
        on_done=lambda index, outcome: finished.append(outcome.task),
    )
    assert started == [(0, 2, "a"), (1, 2, "b")]
    assert finished == ["a", "b"]


def test_summarize_reads_like_a_sentence() -> None:
    assert summarize([]) == "Nothing to do."
    assert summarize([TaskOutcome("open chrome", True, "opened chrome", 2)]) == "opened chrome"
    two = summarize([TaskOutcome("open chrome", True, "ok", 1), TaskOutcome("email me", True, "sent", 3)])
    assert two.startswith("All 2 done.")
    mixed = summarize(
        [TaskOutcome("open chrome", True, "ok", 1), TaskOutcome("email me", False, "", 2, "no mail app")]
    )
    assert "1 of 2 done" in mixed
    assert "no mail app" in mixed
