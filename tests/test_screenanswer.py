"""A question about the screen is answered, by a model on this machine, or refused in words.

Three things are held here, and each of them is a way this feature could go wrong while
looking right:

* the answer comes from the picture and the question, and it reaches the person - the
  live loop says it instead of saying "that sounded like a question";
* the picture does not leave the machine: a hosted provider is refused *before* a frame
  is captured, and a model that cannot see is never handed one;
* when there is no local model, a password field may have focus, or there is no screen
  at all, the person is told which of those it is and nothing is invented.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from drishti import screenanswer
from drishti.engine.types import Frame
from drishti.live import LiveSession
from drishti.voice.stream import ScriptedBackend, StreamingTranscriber


def frame() -> Frame:
    return Frame(jpeg=b"jpeg", width=100, height=80, t=0.0)


class Provider:
    """A local provider that answers in words and writes down what it was shown."""

    supports_images = True
    supports_audio_in = False

    def __init__(self, name: str = "ollama:qwen3-vl:2b", reply: str = "A settings window with a Save button.") -> None:
        self.name = name
        self.reply = reply
        self.shown: list[list[Frame]] = []
        self.asked: list[str] = []

    async def stream(self, messages: Any, *, images: Any = (), tools: Any = (), max_tokens: int = 800) -> Any:
        self.shown.append(list(images))
        self.asked.append(messages[-1].content)
        for word in self.reply.split(" "):
            yield word + " "


def answerer(**kwargs: Any) -> screenanswer.ScreenAnswerer:
    kwargs.setdefault("provider", Provider())
    kwargs.setdefault("capture", frame)
    return screenanswer.ScreenAnswerer(**kwargs)


def ask(built: screenanswer.ScreenAnswerer, question: str) -> screenanswer.Answer:
    return asyncio.run(built.answer(question))


# -- the answer reaches the person -----------------------------------------


def test_a_question_about_the_screen_is_answered_from_the_picture() -> None:
    provider = Provider()
    built = answerer(provider=provider)
    found = ask(built, "what is on my screen?")
    assert found.state == screenanswer.ANSWERED
    assert found.answered is True
    assert "settings window" in found.text
    assert found.frame_sent is True
    assert len(provider.shown[0]) == 1, "the frame is what the answer is read from"
    assert provider.asked == ["what is on my screen?"]


def test_the_answer_is_one_short_block_not_a_paragraph() -> None:
    built = answerer(provider=Provider(reply=" ".join(["word"] * 200)), max_chars=40)
    found = ask(built, "what does it say on screen")
    assert len(found.text) <= 40


def test_the_live_loop_answers_instead_of_refusing() -> None:
    """The way a person reaches it: hold the key, ask, hear the answer."""
    asked: list[str] = []

    def answer(question: str) -> str:
        asked.append(question)
        return "It is a settings window with a Save button."

    live = LiveSession(
        transcriber=StreamingTranscriber(ScriptedBackend(answers=["x"])),
        run_goal=lambda goal, language="": {"ok": True, "summary": goal},
        answer=answer,
    )
    results = live.act("what is on my screen?")
    assert results == [], "an answered question is not a task"
    assert asked == ["what is on my screen?"]
    assert live.pill.phase == "say"
    assert "settings window" in live.pill.transcript
    assert live.stats.answered == 1
    assert live.stats.refused == 0


def test_a_question_with_nothing_to_answer_it_keeps_the_old_refusal() -> None:
    """No answerer, no invented answer: the sentence a person already got."""
    live = LiveSession(
        transcriber=StreamingTranscriber(ScriptedBackend(answers=["x"])),
        run_goal=lambda goal, language="": {"ok": True, "summary": goal},
    )
    assert live.act("what is on my screen?") == []
    assert live.stats.refused == 1
    assert live.stats.answered == 0
    assert "not done anything" in live.pill.transcript


# -- the picture does not leave the machine --------------------------------


def test_a_hosted_model_is_refused_before_a_frame_is_taken() -> None:
    provider = Provider(name="openai:gpt-6.1-terra")
    taken: list[int] = []

    def capture() -> Frame:
        taken.append(1)
        return frame()

    found = ask(answerer(provider=provider, capture=capture), "what is on my screen?")
    assert found.state == screenanswer.NOT_LOCAL
    assert found.frame_sent is False
    assert taken == [], "the frame must not be captured for a model that would carry it off"
    assert provider.shown == []


def test_a_model_that_cannot_see_is_never_handed_a_frame() -> None:
    provider = Provider(name="ollama:qwen3:8b")
    found = ask(answerer(provider=provider), "what is this error on my screen")
    assert found.state == screenanswer.CANNOT_SEE
    assert found.frame_sent is False
    assert provider.shown == []


def test_a_password_field_that_may_have_focus_withholds_the_frame() -> None:
    taken: list[int] = []

    def capture() -> Frame:
        taken.append(1)
        return frame()

    built = answerer(capture=capture, privacy=lambda: {"role": "edit", "secure": True, "app": "Chrome"})
    found = ask(built, "what is on my screen?")
    assert found.state == screenanswer.PRIVATE
    assert "password" in found.text
    assert taken == [], "nothing is captured when the frame would not be sent"


def test_a_field_whose_secrecy_cannot_be_read_withholds_the_frame() -> None:
    """The same rule both capture paths use: a field with no answer is a field withheld."""
    built = answerer(privacy=lambda: {"role": "edit", "app": "Chrome"})
    found = ask(built, "what is on my screen?")
    assert found.state == screenanswer.PRIVATE


def test_an_ordinary_focused_field_does_not_withhold_the_frame() -> None:
    built = answerer(privacy=lambda: {"role": "edit", "secure": False, "app": "Chrome"})
    assert ask(built, "what is on my screen?").state == screenanswer.ANSWERED


# -- when there is nothing to answer with ----------------------------------


def test_no_local_model_is_a_sentence_that_names_the_command() -> None:
    """The stated behaviour: nothing invented, nothing sent, the fix in the sentence."""
    built = screenanswer.ScreenAnswerer(
        provider=None,
        capture=frame,
        missing="the local vision model (ollama:qwen3-vl:2b) does not have that model pulled. "
        "Get it with: ollama pull qwen3-vl:2b",
    )
    found = ask(built, "what is on my screen?")
    assert found.state == screenanswer.NO_MODEL
    assert "ollama pull qwen3-vl:2b" in found.text
    assert found.frame_sent is False


def test_this_machine_with_no_pulled_model_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    from drishti.engine import local_llm

    suggestion = SimpleNamespace(
        spec="ollama:qwen3-vl:2b",
        line=lambda: "Get it with: ollama pull qwen3-vl:2b. Drishti does not download models.",
    )
    monkeypatch.setattr(local_llm, "suggest", lambda config=None, measured=None: suggestion)
    monkeypatch.setattr(
        local_llm,
        "probe",
        lambda spec, config=None, **kwargs: local_llm.LocalState("ready", ("qwen3:8b",)),
    )
    built = screenanswer.for_this_machine(capture=frame)
    found = ask(built, "what is on my screen?")
    assert found.state == screenanswer.NO_MODEL
    assert "ollama pull qwen3-vl:2b" in found.text
    assert "did not look" in found.text


def test_no_screen_is_its_own_sentence() -> None:
    found = ask(answerer(capture=lambda: None), "what is on my screen?")
    assert found.state == screenanswer.NO_FRAME
    assert found.frame_sent is False


def test_a_slow_model_is_a_sentence_not_a_hang() -> None:
    class Slow(Provider):
        async def stream(self, messages: Any, *, images: Any = (), tools: Any = (), max_tokens: int = 800) -> Any:
            await asyncio.sleep(5)
            yield "late"

    found = ask(answerer(provider=Slow(), timeout_s=0.01), "what is on my screen?")
    assert found.state == screenanswer.NO_ANSWER
    assert "did not answer" in found.text


def test_a_model_that_says_nothing_is_not_an_empty_answer() -> None:
    found = ask(answerer(provider=Provider(reply="   ")), "what is on my screen?")
    assert found.state == screenanswer.NO_ANSWER
    assert found.text


# -- which questions this answers ------------------------------------------


@pytest.mark.parametrize(
    "question",
    [
        "what is on my screen?",
        "screen lo em undi",
        "what does this window say",
        "స్క్రీన్ మీద ఏమి ఉంది",
        "स्क्रीन पर क्या है",
    ],
)
def test_the_ways_he_asks_about_the_screen(question: str) -> None:
    assert screenanswer.asks_about_screen(question) is True


@pytest.mark.parametrize(
    "question",
    [
        "what is the capital of France",
        "open chrome",
        "how much is a train ticket to Delhi",
        "what time is it",
    ],
)
def test_a_question_that_is_not_about_the_screen_is_not_answered_from_it(question: str) -> None:
    assert screenanswer.asks_about_screen(question) is False
    provider = Provider()
    found = ask(answerer(provider=provider), question)
    assert found.state == screenanswer.NOT_A_SCREEN_QUESTION
    assert provider.shown == [], "a general question must not carry a screenshot to a model"


# -- the command line ------------------------------------------------------


def test_the_command_line_answers_and_exits_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`drishti look` is the same object a person reaches from a terminal."""
    from drishti import cli

    class Built:
        async def answer(self, question: str) -> screenanswer.Answer:
            assert question == "what is on my screen?"
            return screenanswer.Answer(
                screenanswer.ANSWERED,
                "A settings window with a Save button.",
                model="ollama:qwen3-vl:2b",
                frame_sent=True,
            )

    monkeypatch.setattr(screenanswer, "for_this_machine", lambda config=None, **kwargs: Built())
    args = cli.build_parser().parse_args(["look", "what is on my screen?"])
    assert args.func(args) == 0
    assert "settings window" in capsys.readouterr().out


def test_the_command_line_exits_one_when_it_could_not_answer(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A script can tell an answer from the sentence about why there is none."""
    from drishti import cli

    class Built:
        async def answer(self, question: str) -> screenanswer.Answer:
            return screenanswer.Answer(screenanswer.NO_MODEL, "there is no local vision model here")

    monkeypatch.setattr(screenanswer, "for_this_machine", lambda config=None, **kwargs: Built())
    args = cli.build_parser().parse_args(["look"])
    assert args.func(args) == 1
    assert "no local vision model" in capsys.readouterr().out


def test_a_focus_report_that_cannot_be_read_withholds_the_frame() -> None:
    """Fail closed: a report this code cannot read is not a report that says it is safe."""
    taken: list[int] = []

    def capture() -> Frame:
        taken.append(1)
        return frame()

    def broken() -> Any:
        raise OSError("no window server")

    found = ask(answerer(capture=capture, privacy=broken), "what is on my screen?")
    assert found.state == screenanswer.PRIVATE
    assert taken == []
