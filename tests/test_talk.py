"""The join: a held chord, the pill, and a turn - driven without a keyboard.

Nothing here needs a microphone, a window or Windows. What it pins is the order of
the three pieces and, more importantly, that every failure reaches the pill instead
of a console nobody is looking at.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from drishti.pill.model import PillModel
from drishti.talk import Talk


@dataclass
class FakePainter:
    opened: bool = True
    open_calls: int = 0
    painted: list[PillModel] = field(default_factory=list)
    closed: int = 0

    def open(self) -> bool:
        self.open_calls += 1
        return self.opened

    def paint(self, model: PillModel) -> None:
        self.painted.append(model)

    def close(self) -> None:
        self.closed += 1

    @property
    def last(self) -> PillModel:
        assert self.painted, "the pill was never painted"
        return self.painted[-1]


@dataclass
class FakeTranscript:
    text: str
    final: bool = True
    confidence: float = 1.0


class FakeSession:
    def __init__(self, finals: list[FakeTranscript] | None = None, raises: Exception | None = None) -> None:
        self.pill = PillModel()
        self.finals = finals if finals is not None else [FakeTranscript("search for jev")]
        self.raises = raises
        self.holds = 0
        self.releases = 0
        self.ran: list[str] = []
        self.pushed: list[bytes] = []
        self.levels: list[float] = []

    def hold_started(self, *, muted: bool = False) -> PillModel:
        self.holds += 1
        return self.pill.listening()

    def hold_released(self) -> list[FakeTranscript]:
        self.releases += 1
        return self.finals

    def run_utterance(self, text: str, *, confidence: float = 1.0) -> list[dict[str, Any]]:
        if self.raises is not None:
            raise self.raises
        self.ran.append(text)
        self.pill.plan(["Clicked the search field", "Typed jev"])
        return [{"ok": True}]

    def push_audio(self, pcm: bytes) -> None:
        self.pushed.append(pcm)

    def level(self, rms: float) -> None:
        self.levels.append(rms)


class FakeHook:
    def __init__(self, installs: bool = True) -> None:
        self.installs = installs
        self.installed = 0
        self.removed = 0

    def install(self) -> bool:
        self.installed += 1
        return self.installs

    def uninstall(self) -> None:
        self.removed += 1


def test_starting_opens_the_pill_and_shows_it_waiting() -> None:
    painter = FakePainter()
    talk = Talk(FakeSession(), painter, hook=FakeHook())
    assert talk.start() is True
    assert painter.open_calls == 1
    assert painter.last.phase == "idle" or painter.last.headline()


def test_a_pill_that_cannot_open_says_so_and_does_not_start() -> None:
    painter = FakePainter(opened=False)
    said: list[str] = []
    talk = Talk(FakeSession(), painter, hook=FakeHook(), on_error=said.append)
    assert talk.start() is False
    assert talk.started is False
    assert any("pill" in line for line in said)


def test_a_hotkey_that_cannot_be_registered_says_so() -> None:
    said: list[str] = []
    painter = FakePainter()
    talk = Talk(FakeSession(), painter, hook=FakeHook(installs=False), on_error=said.append)
    assert talk.start() is False
    assert any("Ctrl+Alt+Space" in line for line in said)
    assert painter.last.phase == "error"


def test_the_chord_paints_listening_then_runs_the_turn() -> None:
    session = FakeSession()
    painter = FakePainter()
    talk = Talk(session, painter, hook=FakeHook())
    talk.start()
    talk.on_press()
    assert session.holds == 1
    assert session.pill.phase == "listen"
    talk.on_release()
    assert session.releases == 1
    assert session.ran == ["search for jev"]
    assert session.pill.phase == "plan"


def test_a_release_that_heard_nothing_says_so_instead_of_running_an_empty_turn() -> None:
    session = FakeSession(finals=[])
    painter = FakePainter()
    talk = Talk(session, painter, hook=FakeHook())
    talk.start()
    talk.on_press()
    talk.on_release()
    assert session.ran == []
    assert "did not catch" in (painter.last.detail() + painter.last.headline()).lower()


def test_a_turn_that_raises_is_shown_on_the_pill() -> None:
    """A brain that is not there must not vanish into a console nobody reads."""
    session = FakeSession(raises=RuntimeError("no brain on 8765"))
    painter = FakePainter()
    said: list[str] = []
    talk = Talk(session, painter, hook=FakeHook(), on_error=said.append)
    talk.start()
    talk.on_press()
    talk.on_release()
    assert painter.last.phase == "error"
    assert "no brain on 8765" in painter.last.reason
    assert said and "no brain" in said[0]


def test_audio_only_moves_while_the_chord_is_held() -> None:
    session = FakeSession()
    talk = Talk(session, FakePainter(), hook=FakeHook())
    talk.start()
    talk.on_block(b"pcm", 0.4)
    assert session.pushed == []  # nothing held: nothing recorded
    talk.on_press()
    talk.on_block(b"pcm", 0.4)
    assert session.pushed == [b"pcm"]
    assert session.levels == [0.4]


def test_the_talk_command_exists_and_points_at_the_loop() -> None:
    from drishti.cli import build_parser

    parser = build_parser()
    args = parser.parse_args(["talk"])
    assert args.func.__name__ == "_cmd_talk"
