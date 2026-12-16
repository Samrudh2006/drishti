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
        config=SimpleNamespace(direct_tools=True, artifact_dir=str(tmp), max_turns=3),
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


def test_the_same_instruction_with_nothing_in_front_builds_the_file(tmp_path: Path) -> None:
    """No window, no evidence, and building the file is the right answer."""
    brain = brain_for(tmp_path, NoClient())
    built = asyncio.run(brain.direct_artifact("type release notes, first draft"))
    assert built is not None and built.status == "error"  # built, but nobody was told
    assert list(tmp_path.glob("*.md")), "the file was not built"
