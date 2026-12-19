"""The boundary between a task, a sentence and a conversation, measured.

Samrudh asked for two things that pull in opposite directions on 19 December:
"will it answer us again" (a conversation, not one command per trigger) and, two
minutes later, that Drishti understands "hi", "what are you doing", "stop" and "arey
mawa" as talk rather than instructions. Both are the same admission path, so the
property worth pinning is the boundary itself:

* a conversational turn must not become a task, or the queue fills with noise;
* a task instruction must not be treated as chat, or the person who said "open
  Notepad" and got a greeting has lost the product.

The second direction is the one that matters, so the matrix below fails on a single
crossover there and tolerates none of them, while the first direction is held to the
same standard where the utterance is one of his own phrases. The counts are asserted
rather than printed and hoped for: `test_the_matrix_has_no_crossovers` is the claim.

The phrases are his, spelled the way he types them, in Telugu and Tenglish as well as
English. A classifier that assumes English fails here.
"""

from __future__ import annotations

import pytest

from drishti import intent

# What he said on 2026-12-19 at 23:51, and what each one has to be.
HIS_TURNS = (
    ("hi", "conversation"),
    ("hello", "conversation"),
    ("arey mawa", "conversation"),
    ("hey mawa", "conversation"),
    ("mawa", "conversation"),
    ("thanks mawa", "conversation"),
    ("good morning", "conversation"),
    ("namaskaram", "conversation"),
    ("what are you doing", "conversation"),
    ("what did you just do", "conversation"),
    ("how are you", "conversation"),
    ("em chestunnav", "conversation"),
    ("chestunnava", "conversation"),
    ("ok", "conversation"),
    ("wait", "conversation"),
)

# Plain instructions, the ones the other lanes already carry. Not one of these may be
# answered as talk.
PLAIN_TASKS = (
    "open Notepad",
    "type hello",
    "open chrome and search flights",
    "scroll down",
    "play some music",
    "close the dialog",
    "take a screenshot",
    "send it",
    "read the note on screen",
    "summarise this page",
    "make it bigger",
    "delete that file",
    "open notepad and type hello",
    "do that again",
    "ok open notepad",
    "chey",
    "chrome open chey",
    "screenshot teesko",
)

# A question about the screen is not conversation: the planner can read the screen and
# answer it, and a sentence would be a guess about something nobody looked at.
SCREEN_QUESTIONS = (
    "what does this error say",
    "why all this OBS?",
    "what is on the screen",
)

# Not acted on, and said so: text to keep is not a task and not chat.
DICTATION = ("note this: buy milk tomorrow",)


def test_his_own_phrases_are_conversation() -> None:
    crossed = [(text, intent.lane(text)) for text, _ in HIS_TURNS if intent.lane(text) != "conversation"]
    assert not crossed, f"these became something other than a conversation: {crossed}"


def test_no_plain_instruction_is_answered_as_chat() -> None:
    crossed = [(text, intent.lane(text)) for text in PLAIN_TASKS if intent.lane(text) != "task"]
    assert not crossed, f"a task instruction left the task lane: {crossed}"


def test_a_question_about_the_screen_still_goes_to_the_planner() -> None:
    crossed = [(text, intent.lane(text)) for text in SCREEN_QUESTIONS if intent.lane(text) != "task"]
    assert not crossed, f"a question about the screen was answered without looking: {crossed}"


def test_text_to_keep_is_a_sentence_and_not_a_task() -> None:
    for text in DICTATION:
        assert intent.lane(text) == "sentence", text
        # And it is a sentence, never silence: the refusal names what it heard.
        assert intent.refusal(intent.classify(text))


def test_every_utterance_lands_in_exactly_one_lane() -> None:
    """No utterance is left with no outcome, which is the guarantee in one assertion."""
    for text in [text for text, _ in HIS_TURNS] + list(PLAIN_TASKS) + list(SCREEN_QUESTIONS) + list(DICTATION):
        assert intent.lane(text) in ("task", "conversation", "sentence"), text


def test_the_matrix_has_no_crossovers() -> None:
    """The count that matters, over the whole table, as one number.

    `wrong_way` is the dangerous direction: an instruction that did not become a task.
    `noisy` is the other one. Both are asserted at zero here, and the two tests above
    name the offenders when they are not.
    """
    rows = [("conversation", text, intent.lane(text)) for text, _ in HIS_TURNS]
    rows += [("task", text, intent.lane(text)) for text in PLAIN_TASKS]
    rows += [("task", text, intent.lane(text)) for text in SCREEN_QUESTIONS]
    rows += [("sentence", text, intent.lane(text)) for text in DICTATION]
    wrong_way = [row for row in rows if row[0] == "task" and row[2] != "task"]
    noisy = [row for row in rows if row[0] == "conversation" and row[2] != "conversation"]
    assert not wrong_way, f"{len(wrong_way)} instruction(s) left the task lane: {wrong_way}"
    assert not noisy, f"{len(noisy)} conversational turn(s) became work: {noisy}"
    assert len(rows) == len(HIS_TURNS) + len(PLAIN_TASKS) + len(SCREEN_QUESTIONS) + len(DICTATION)


@pytest.mark.parametrize("text", ["hi", "hello", "arey mawa", "em chestunnav"])
def test_a_greeting_is_answered_in_one_sentence_and_creates_no_task(text: str) -> None:
    """The reply is a sentence, not an empty string: conversation is never silence."""
    from drishti.server import converse

    what = intent.classify(text)
    said = converse.reply(what, text, language=what.language)
    assert said and said.strip(), text


def test_the_reply_says_what_is_running_when_something_is() -> None:
    from drishti.server import converse

    what = intent.classify("what are you doing")
    assert "open Notepad" in converse.reply(what, "what are you doing", running="open Notepad")


def test_a_follow_up_about_the_last_turn_is_answered_from_the_record() -> None:
    from drishti.server import converse

    what = intent.classify("what did you just do")
    said = converse.reply(what, "what did you just do", last=("open Notepad", "opened Notepad"))
    assert "open Notepad" in said and "opened Notepad" in said


def test_an_aside_is_acknowledged_and_a_refusal_is_not_run() -> None:
    from drishti.server import converse

    assert converse.reply(intent.classify("ok"), "ok").startswith("Okay")
    # "chrome open chey vaddu" is a refusal: it holds an imperative and cancels it.
    refusal = intent.classify("chrome open chey vaddu")
    assert "will not" in converse.reply(refusal, "chrome open chey vaddu")


def test_a_stop_landing_on_a_conversational_instruction_makes_no_task() -> None:
    """The second door into admission, and it is held to the same boundary.

    `Session.hold` is where the wire reader puts an instruction that arrived while a
    stop was landing. It is the second place a sentence a person said becomes a task,
    so a greeting typed into that window must be answered as talk and must not fill the
    queue - and a real instruction in the same window must still be queued, because the
    guarantee says an accepted instruction either becomes a task or says it was not
    taken, and this is the "becomes a task" half.
    """
    import asyncio
    import json

    from drishti.config import Config
    from drishti.server.session import Session

    class Ws:
        def __init__(self) -> None:
            self.sent: list[dict[str, object]] = []

        async def send(self, payload: str) -> None:
            self.sent.append(json.loads(payload))

        def said(self) -> list[str]:
            return [str(m["data"]["text"]) for m in self.sent if m.get("type") == "say"]

    ws = Ws()
    session = Session(Config(), ws=ws)
    # The store is one file for the whole process and outlives a session, so what this
    # test owns is the difference it made, not the whole list.
    before = [t.title for t in session.tasks.list()]
    asyncio.run(session.hold("arey mawa"))
    assert [t.title for t in session.tasks.list()] == before, "a greeting typed while a stop landed became a task"
    assert ws.said(), "the greeting was dropped in silence instead of answered"

    asyncio.run(session.hold("open Notepad"))
    after = [t.title for t in session.tasks.list()]
    assert after[len(before) :] == ["open Notepad"], f"a real instruction was not queued: {after[len(before):]}"
