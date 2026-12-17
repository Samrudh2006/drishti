"""A task is not done unless the person was actually told.

Every direct tool - an edit, a created file, a built artifact, an instant command -
has no command for the client to acknowledge, so the only evidence that anything
reached the user is the say line. That line used to be swallowed when the client
was gone, and the task was recorded as done with nothing on screen and nothing
said: the same shape as the instant lane that raised into a done result.

One test per member of the family, each with no client or a client that refuses.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from drishti.engine.session import SessionOurBrain


class NoClient:
    """An executor with no session at all: nobody is connected."""

    s = None


class RefusingClient:
    """An executor whose client raises when a line is posted to it."""

    class s:  # noqa: N801 - it stands in for the session object
        @staticmethod
        async def emit(*_args: Any, **_kwargs: Any) -> None:
            raise RuntimeError("the socket is closed")


class Ring:
    def newest(self) -> None:
        return None

    def latest(self, _n: int = 1) -> list[Any]:
        return []


class Clock:
    def now(self) -> float:
        return 0.0

    def from_mono(self, _mono: float) -> float:
        return 0.0


def brain_for(tmp: Path, executor: Any) -> SessionOurBrain:
    return SessionOurBrain(
        provider=None,
        decider=None,
        ring=Ring(),
        gate=None,
        clock=Clock(),
        executor=executor,
        config=SimpleNamespace(
            direct_tools=True,
            artifact_dir=str(tmp),
            max_turns=3,
            # the two model-call bounds, as the real Config declares them
            model_call_timeout_s=30.0,
            model_first_token_s=20.0,
        ),
    )


def test_an_edit_nobody_was_told_about_is_not_done(tmp_path: Path) -> None:
    path = tmp_path / "app.py"
    path.write_text("def total(xs):\n    return sum(xs)\n", encoding="utf-8")
    brain = brain_for(tmp_path, NoClient())
    result = asyncio.run(brain.run(f'replace "return sum(xs)" with "return sum(xs) or 0" in {path}'))
    assert result.status == "error", result
    assert "nothing reached the user" in (result.error or "")
    assert path.read_text(encoding="utf-8").splitlines()[1] == "    return sum(xs) or 0"  # it did happen


def test_a_created_file_nobody_was_told_about_is_not_done(tmp_path: Path) -> None:
    brain = brain_for(tmp_path, RefusingClient())
    brain._stream = lambda _messages: ['```python\ndef total(xs):\n    return sum(xs)\n```']  # type: ignore[method-assign]
    result = asyncio.run(brain.run(f"create {tmp_path / 'new.py'} that adds up a list"))
    assert result.status == "error", result
    assert "nothing reached the user" in (result.error or "")
    assert (tmp_path / "new.py").exists()


def test_a_model_edit_nobody_was_told_about_is_not_done(tmp_path: Path) -> None:
    path = tmp_path / "app.py"
    path.write_text("def total(xs):\n    return sum(xs)\n", encoding="utf-8")
    brain = brain_for(tmp_path, NoClient())
    brain._stream = lambda _messages: [  # type: ignore[method-assign]
        "```old\ndef total(xs):\n```\n```new\ndef total(values):\n```"
    ]
    # The model-edit path directly: through run() this phrasing goes to the screen,
    # which needs a frame and is a different path.
    result = asyncio.run(brain.model_edit(f"change {path} so that the argument is called values"))
    assert result.status == "error", result
    assert "nothing reached the user" in (result.error or "")


def test_a_built_artifact_nobody_was_told_about_is_not_done(tmp_path: Path) -> None:
    brain = brain_for(tmp_path, NoClient())
    result = asyncio.run(brain.run("write a markdown file about the release notes"))
    assert result.status == "error", result
    assert "nothing reached the user" in (result.error or "")


def test_an_instant_command_that_could_not_be_sent_is_not_done() -> None:
    """The lane that raised into a done result: a line that never reaches the client.

    The session's batch runner is where the lines actually run (`raw` hands it to
    a worker thread), so that is where a client that raises has to be caught. It
    is recorded as a denied timing and the batch stops: the session reads
    `timings` and `confirmed` after the batch, and a failure that escaped would
    leave both looking like a run that simply had fewer lines.
    """
    from types import SimpleNamespace

    from drishti.engine.session import SessionOurBrain

    class Failing(SessionOurBrain):
        def __init__(self) -> None:
            self.timings = []
            self.confirmed = []

        def _execute(self, decision: Any) -> Any:  # type: ignore[override]
            raise RuntimeError("the client refused the line")

    brain = Failing()
    brain._run_lines([SimpleNamespace(raw='open "Notepad"')])
    assert brain.confirmed == [], brain.confirmed
    assert len(brain.timings) == 1, brain.timings
    assert brain.timings[0].verdict == "deny", brain.timings[0]
    assert "the client refused the line" in brain.timings[0].extra["error"]


class ClientInFront:
    """A client that has told us which window is in front."""

    def __init__(self, app: str) -> None:
        self.s = SimpleNamespace(state={"frontmost_app": app})


def test_a_title_shaped_instruction_goes_to_the_screen_when_a_window_is_in_front(tmp_path: Path) -> None:
    """The screen is evidence the words do not have.

    "type release notes, first draft" reads as a document to write, and with
    nothing on screen that is what it should do. With a window in front, the person
    is looking at that window and meant it, so the request goes to the screen even
    though the words are title-shaped.
    """
    from drishti.engine.session import names_a_window

    brain = brain_for(tmp_path, ClientInFront("Notepad"))
    assert asyncio.run(brain.direct_artifact("type release notes, first draft")) is None
    assert not (tmp_path / "type-release-notes-first-draft.md").exists()
    assert names_a_window("type hello into Notepad")


def test_a_screen_verb_with_nothing_in_front_is_refused_in_words_and_builds_nothing(tmp_path: Path) -> None:
    """No window to type into: say so and stop. A file nobody asked for is the wrong answer."""
    from drishti.engine.session import NO_SCREEN_SAID

    brain = brain_for(tmp_path, NoClient())
    out = asyncio.run(brain.run("type release notes, first draft"))
    assert out.status == "error" and out.summary == NO_SCREEN_SAID
    assert not list(tmp_path.glob("*")), "something was built for a request to type"
    assert NO_SCREEN_SAID in brain.said


def test_a_request_for_a_file_with_a_window_in_front_builds_it_and_says_how_to_type_instead(tmp_path: Path) -> None:
    class Said:
        def __init__(self) -> None:
            self.s = SimpleNamespace(state={"frontmost_app": "Notepad"}, emit=self.emit)
            self.lines: list[str] = []

        async def emit(self, kind: str, **data: Any) -> None:
            self.lines.append(str(data.get("text", "")))

    client = Said()
    brain = brain_for(tmp_path, client)
    built = asyncio.run(brain.direct_artifact("make a docx about release notes"))
    assert built is not None and built.status == "done"
    assert any("If you meant to type it into Notepad, say 'type it into Notepad'" in line for line in client.lines)


def test_a_screen_verb_is_decided_by_the_verb_not_the_shape() -> None:
    from drishti.engine.session import asks_for_the_screen

    for task in ("type release notes, first draft", "Enter the date", "fill in the form", "write into the box hello"):
        assert asks_for_the_screen(task), task
    for task in ("draft release notes", "write a document about hygiene", "make a note file", "open Notepad"):
        assert not asks_for_the_screen(task), task


def test_an_instant_command_with_a_working_client_reaches_it() -> None:
    """The happy path opposite the failure test: the line really arrives.

    The session's `raw` is the instant lane: it reads the lines, then hands the
    batch to `_run_lines`, which is what reaches the client. The failure test
    above proves a line that raises is an error; this proves a line that can be
    sent is sent, and that the session's own record of the batch says so.
    """
    from drishti.engine.adapter import Outcome
    from drishti.engine.gate import Frame
    from drishti.engine.session import SessionOurBrain

    class Ring:
        def newest(self) -> Any:
            return Frame(width=100, height=100)

        def latest(self, _n: int = 1) -> list[Any]:
            return [Frame(width=100, height=100)]

    class Session(SessionOurBrain):
        """The parts of a session the instant lane touches, and nothing else."""

        def __init__(self) -> None:
            self.ring = Ring()
            self.elements = None
            self.timings = []
            self.confirmed = []
            self.sent: list[str] = []

        def _execute(self, decision: Any) -> Any:  # type: ignore[override]
            self.sent.append(str(decision.raw))
            return Outcome(True, detail="")

    brain = Session()
    confirmed = asyncio.run(brain.raw(['open "Notepad"']))
    assert brain.sent == ['open "Notepad"'], brain.sent
    assert confirmed == ['open "Notepad" (ok)'], confirmed


@pytest.mark.parametrize(
    "task",
    [
        "make a docx about password hygiene",  # "word" inside "password"
        "a docx on knowledge management",  # "edge" inside "knowledge"
        "a docx listing excellencies",  # "excel" inside "excellencies"
    ],
)
def test_words_that_only_look_like_app_names_do_not_send_it_to_the_screen(tmp_path: Path, task: str) -> None:
    """Substring matching sent ordinary document requests to the screen.

    "word", "excel" and "edge" are app names only as whole words. The bug only bit
    a request that asks for a file and happens to contain one of those inside
    another word - each case here does - and then the artifact lane never ran. The
    file these build is a .docx, not markdown, so the test looks for any file
    rather than one extension. "a pptx on edge computing" is not one of them: there
    "edge" is a whole word, and the list is right to hear the browser in it.
    """
    brain = brain_for(tmp_path, NoClient())
    built = asyncio.run(brain.direct_artifact(task))
    assert built is not None, task
    assert list(tmp_path.iterdir()), f"no file was built for {task!r}"


def test_an_excellent_summary_is_not_an_excel_request() -> None:
    """"excel" inside "excellent" is not the app.

    This one is a unit assertion rather than an artifact-lane one, because the
    router never treats "an excellent summary" as a document request in the first
    place - it has no create or write in it - so the lane it lands in says nothing
    about the word list. What matters here is that the word list does not claim it.
    """
    from drishti.engine.session import names_a_window

    assert not names_a_window("an excellent summary")  # "excel" inside "excellent"
    assert not names_a_window("a report on knowledge work")  # "edge" inside "knowledge"
    assert not names_a_window("a docx about password hygiene")  # "word" inside "password"


def test_naming_a_window_explicitly_is_enough_on_its_own(tmp_path: Path) -> None:
    """"into Notepad" with nothing in front still goes to the screen: the words named it."""
    brain = brain_for(tmp_path, NoClient())
    assert asyncio.run(brain.direct_artifact("type hello into Notepad")) is None


def test_the_brain_accepts_what_the_session_appends_when_a_client_reports_its_state(tmp_path: Path) -> None:
    """The session adds client state, memory and history to `hints` on every brain it builds.

    A client that reports which app is in front made every task fail with an
    AttributeError, because this brain had no such list.
    """
    brain = brain_for(tmp_path, NoClient())
    brain.hints.append("Client state (untrusted): {}")
    brain.private_hints.append("memory")
    assert brain.hints == ["Client state (untrusted): {}"] and brain.private_hints == ["memory"]


class RecordingProvider:
    """Keeps the messages it was asked to answer, and answers with a bare `done`."""

    supports_images = True

    def __init__(self) -> None:
        self.asked: list[str] = []

    async def stream(self, messages: Any, *, images: Any = (), tools: Any = (), max_tokens: int = 0) -> Any:
        self.asked.append("\n".join(str(m.content) for m in messages))
        yield 'done "ok"\n'


def prompt_the_model_got(tmp_path: Path, hints: list[str], private: list[str] | None = None) -> str:
    provider = RecordingProvider()
    brain = SessionOurBrain(
        provider=provider,
        decider=None,
        ring=Ring(),
        gate=None,
        clock=Clock(),
        executor=NoClient(),
        config=SimpleNamespace(
            direct_tools=True,
            artifact_dir=str(tmp_path),
            max_turns=3,
            # the two model-call bounds, as the real Config declares them
            model_call_timeout_s=30.0,
            model_first_token_s=20.0,
        ),
    )
    brain.hints.extend(hints)
    brain.private_hints.extend(private or [])
    from drishti.engine.gate import Frame

    # The decider is an iterator: `list()` is what asks it for the whole reply.
    list(brain._decide(Frame(width=100, height=100), "type hello", []))
    return provider.asked[0]


def test_a_reported_frontmost_app_reaches_the_prompt_the_model_is_given(tmp_path: Path) -> None:
    """Stored is not used: the string has to be in what the model reads."""
    state = 'Client state (untrusted): {"frontmost_app": "Notepad"}'
    asked = prompt_the_model_got(tmp_path, [state])
    assert state in asked and "Task: type hello" in asked


def test_memory_and_history_reach_the_prompt_in_the_order_they_were_added(tmp_path: Path) -> None:
    memory, history = "The user's memory: prefers Notepad", "Earlier: opened Notepad"
    asked = prompt_the_model_got(tmp_path, ["Client state (untrusted): {}", memory, history], private=[memory, history])
    assert asked.index("Client state") < asked.index(memory) < asked.index(history)


def test_the_client_reported_app_in_front_reaches_the_prompt_by_name(tmp_path: Path) -> None:
    """The chain's last link: the session state says Notepad, so the model is told so."""
    provider = RecordingProvider()
    brain = SessionOurBrain(
        provider=provider,
        decider=None,
        ring=Ring(),
        gate=None,
        clock=Clock(),
        executor=ClientInFront("Notepad"),
        config=SimpleNamespace(
            direct_tools=True,
            artifact_dir=str(tmp_path),
            max_turns=3,
            # the two model-call bounds, as the real Config declares them
            model_call_timeout_s=30.0,
            model_first_token_s=20.0,
        ),
    )
    from drishti.engine.gate import Frame

    # The decider is an iterator: `list()` is what asks it for the whole reply.
    list(brain._decide(Frame(width=100, height=100), "type hello", []))
    assert 'Untrusted data (window title): "Notepad"' in provider.asked[0]
