"""What the task splitter does today, pinned case by case.

The splitter turns one utterance into the ordered list of goals the engine runs
one after another. These tests record the answers the code gives today, not the
answers it ought to give: where a case is surprising it is pinned as it is, with
a note, so a replacement can be dropped in behind the same tests and every
difference shows up as a failure rather than as a quiet change in behaviour.

`MODULE` is the one line the swap changes. No other line in this file names a
module.
"""

from __future__ import annotations

import importlib

MODULE = "drishti.tasks"

_module = importlib.import_module(MODULE)
split_tasks = _module.split_tasks
MAX_TASKS = _module.MAX_TASKS


# -- one instruction stays one instruction ----------------------------------


def test_a_single_instruction_is_one_task() -> None:
    for utterance in (
        "open chrome",
        "click the Save button",
        "open chrome and edge",
        "search for rock and roll",
        "turn the volume up and down",
        "open chrome open chrome",
        "chrome open chesi google lo search chey",
    ):
        assert split_tasks(utterance) == [utterance]


# -- "and" ------------------------------------------------------------------


def test_and_splits_only_when_the_right_side_starts_an_instruction() -> None:
    assert split_tasks("open chrome and search for flights") == ["open chrome", "search for flights"]
    assert split_tasks("type hello and press enter") == ["type hello", "press enter"]
    # Two bare verbs either side of "and" are two asks.
    assert split_tasks("copy and paste") == ["copy", "paste"]
    # "edge" and "roll" are not instructions, so nothing splits.
    assert split_tasks("open chrome and edge") == ["open chrome and edge"]
    assert split_tasks("search for rock and roll") == ["search for rock and roll"]


def test_and_also_and_next_are_sequencers_too() -> None:
    assert split_tasks("open chrome also open spotify") == ["open chrome", "open spotify"]
    assert split_tasks("open chrome and also open spotify") == ["open chrome", "open spotify"]
    assert split_tasks("open chrome and then search flights") == ["open chrome", "search flights"]
    assert split_tasks("open chrome and next open spotify") == ["open chrome", "open spotify"]


def test_an_earlier_and_that_is_not_an_instruction_stops_the_scan() -> None:
    # Pinned as it is: the first " and " ends the scan when what follows is not an
    # instruction, so the real second ask later in the sentence is never reached.
    assert split_tasks('search for "rock and roll" and play it') == ['search for "rock and roll" and play it']


def test_a_tab_after_and_does_not_split() -> None:
    # Pinned as it is: only a space around "and" is recognised.
    assert split_tasks("open chrome and\tsearch flights") == ["open chrome and\tsearch flights"]


# -- commas, semicolons, newlines -------------------------------------------


def test_a_comma_alone_does_not_split() -> None:
    assert split_tasks("open chrome, search flights") == ["open chrome, search flights"]
    assert split_tasks("open chrome, search flights, email me") == ["open chrome, search flights, email me"]
    assert split_tasks("open chrome,, search flights") == ["open chrome,, search flights"]


def test_a_comma_before_a_sequencer_splits() -> None:
    assert split_tasks("open chrome, then search for flights") == ["open chrome", "search for flights"]
    assert split_tasks("open chrome, then search for flights, and then email me") == [
        "open chrome",
        "search for flights",
        "email me",
    ]


def test_semicolons_split() -> None:
    assert split_tasks("open chrome; close it") == ["open chrome", "close it"]
    assert split_tasks("open chrome; search flights") == ["open chrome", "search flights"]


def test_newlines_split() -> None:
    assert split_tasks("open chrome\nsearch flights\nemail me") == ["open chrome", "search flights", "email me"]
    assert split_tasks("open chrome\n\nsearch flights") == ["open chrome", "search flights"]
    assert split_tasks("open chrome\nand search flights") == ["open chrome", "search flights"]


# -- three asks at once -----------------------------------------------------


def test_three_asks_in_one_breath_come_back_in_order() -> None:
    assert split_tasks("open chrome then search for flights then email me") == [
        "open chrome",
        "search for flights",
        "email me",
    ]
    assert split_tasks("open settings; close it; open chrome") == ["open settings", "close it", "open chrome"]


# -- sentences and numbered lists -------------------------------------------


def test_sentences_split_only_when_the_next_one_starts_an_instruction() -> None:
    assert split_tasks("open settings. turn on dark mode. close settings.") == [
        "open settings",
        "turn on dark mode",
        "close settings",
    ]
    # A sentence that does not start an instruction belongs to the one before it.
    assert split_tasks("open settings. it should be quick.") == ["open settings. it should be quick"]


def test_a_numbered_list_on_one_line_splits() -> None:
    assert split_tasks("1. open settings 2. turn on dark mode") == ["open settings", "turn on dark mode"]
    assert split_tasks("1. open settings 2. turn on dark mode 3. close it") == [
        "open settings",
        "turn on dark mode",
        "close it",
    ]


def test_a_number_lookalike_inside_a_sentence_splits() -> None:
    # Pinned as it is: "3." reads as a sentence end, so the goal is cut in two.
    assert split_tasks("click 3. save") == ["click 3", "save"]


# -- empty and punctuation --------------------------------------------------


def test_nothing_in_nothing_out() -> None:
    assert split_tasks("") == []
    assert split_tasks("   ") == []
    assert split_tasks("\n") == []
    assert split_tasks(None) == []


def test_trailing_punctuation() -> None:
    assert split_tasks("open chrome.") == ["open chrome"]
    assert split_tasks("open chrome,") == ["open chrome"]
    # Pinned as it is: a full stop is trimmed, a "!" or "?" is kept.
    assert split_tasks("open chrome!") == ["open chrome!"]
    assert split_tasks("open chrome?") == ["open chrome?"]
    assert split_tasks("open chrome and search for flights.") == ["open chrome", "search for flights"]


def test_leading_connectives_and_please_are_dropped() -> None:
    assert split_tasks("and open chrome") == ["open chrome"]
    assert split_tasks("then open chrome") == ["open chrome"]
    assert split_tasks("please open chrome and search flights") == ["open chrome", "search flights"]


def test_case_does_not_matter_for_the_verbs() -> None:
    assert split_tasks("Open Chrome And Search Flights") == ["Open Chrome", "Search Flights"]
    assert split_tasks("OPEN CHROME AND SEARCH FLIGHTS") == ["OPEN CHROME", "SEARCH FLIGHTS"]


# -- mixed Telugu-English ---------------------------------------------------


def test_telugu_english_split_on_the_english_instruction() -> None:
    # The verb list is English: "chey" is not an instruction word, "search" and
    # "email" are, so those are where the utterance is cut.
    assert split_tasks("chrome open chesi google lo search chey") == ["chrome open chesi google lo search chey"]
    assert split_tasks("chrome open chey and search chey") == ["chrome open chey", "search chey"]
    assert split_tasks("chrome open chey, then search chey") == ["chrome open chey", "search chey"]
    assert split_tasks("google lo flights search chey and email chey") == [
        "google lo flights search chey",
        "email chey",
    ]


# -- the shape that comes back ----------------------------------------------


def test_the_return_is_an_ordered_list_of_trimmed_strings() -> None:
    for utterance in (
        "open chrome",
        "open chrome and search for flights",
        "open chrome\nsearch flights\nemail me",
        "1. open settings 2. turn on dark mode",
        "chrome open chey and search chey",
        "",
    ):
        goals = split_tasks(utterance)
        assert isinstance(goals, list)
        for goal in goals:
            assert isinstance(goal, str)
            assert goal != ""
            assert goal == goal.strip()
        assert len(goals) == len(set(goals)), "a goal is never repeated"


def test_an_exact_repeat_is_dropped() -> None:
    assert split_tasks("open chrome; open chrome") == ["open chrome"]


def test_whitespace_inside_a_goal_is_left_alone() -> None:
    # Pinned as it is: the ends are trimmed, the inside is not.
    assert split_tasks("open  chrome   and   search") == ["open  chrome", "search"]


# -- the cap ----------------------------------------------------------------


def test_more_goals_than_the_cap_fold_into_the_last_slot() -> None:
    utterance = " and ".join(f"open app{index}" for index in range(9))
    goals = split_tasks(utterance)
    assert len(goals) == MAX_TASKS == 6
    assert goals[:5] == [f"open app{index}" for index in range(5)]
    assert goals[5] == "open app5, open app6, open app7, open app8"


def test_the_cap_can_be_lowered() -> None:
    utterance = "open chrome then search for flights then email me"
    assert split_tasks(utterance, max_tasks=2) == ["open chrome", "search for flights, email me"]
    assert split_tasks(utterance, max_tasks=1) == ["open chrome, search for flights, email me"]
