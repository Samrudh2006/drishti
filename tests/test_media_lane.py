"""The media lane in the session: a command runs, says what happened, and moves on.

`run_media` is the only new path in the session, and the thing it must never do is
leave a task stuck: a media command that ends without closing its task holds the one
acting turn, and every later instruction queues behind it forever. These tests drive
the real `run_media` with a session whose client, store and router are faked, and
nothing else.
"""

from __future__ import annotations

import asyncio
from typing import Any

from drishti.media import MediaCommand, MediaResult, NowPlaying
from drishti.server.session import Session


class Task:
    def __init__(self, task_id: int, title: str) -> None:
        self.id = task_id
        self.title = title
        self.status = "active"


class Store:
    def __init__(self) -> None:
        self.status: str | None = None
        self.notes: list[str] = []

    def note(self, text: str, _task_id: Any) -> None:
        self.notes.append(text)

    def done(self, _task_id: Any) -> None:
        self.status = "done"

    def unverified(self, _task_id: Any) -> None:
        self.status = "unverified"

    def stop(self, _task_id: Any) -> None:
        self.status = "stopped"


class Router:
    """A router that answers with a fixed result, or raises."""

    def __init__(self, result: MediaResult | None = None, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.ran: list[MediaCommand] = []

    def run(self, command: MediaCommand) -> MediaResult:
        self.ran.append(command)
        if self.error is not None:
            raise self.error
        assert self.result is not None
        return self.result


class Lane(Session):
    """A session with the client, the store and the router replaced."""

    def __init__(self, router: Router, *, mode: str = "background") -> None:
        self.cfg = type("Cfg", (), {"max_seconds": 5, "guide": False})()
        self.mode = mode
        self.tasks = Store()
        self.stopped: set[int] = set()
        self.current: Any = None
        self.emitted: list[tuple[str, dict[str, Any]]] = []
        self.router = router
        self.advanced = 0

    def media_router(self) -> Router:
        return self.router

    async def publish_tasks(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    async def emit(self, kind: Any, **data: Any) -> None:
        self.emitted.append((kind, data))

    async def label(self, _value: Any) -> None:
        return None

    async def _run_next_queued(self) -> None:
        self.advanced += 1


PLAYING = NowPlaying("Kesariya", "Arijit Singh", "Spotify", playing=True)


def run(result: MediaResult | None = None, *, error: Exception | None = None, mode: str = "background") -> Lane:
    router = Router(result, error)
    lane = Lane(router, mode=mode)
    task = Task(1, "pause chey")
    asyncio.run(lane.run_media(task, MediaCommand("pause", language="tenglish")))
    return lane


def test_a_confirmed_command_ends_done_and_says_what_is_playing() -> None:
    lane = run(MediaResult(True, "Paused: Kesariya - Arijit Singh (Spotify)", PLAYING, path="keys"))
    assert lane.tasks.status == "done"
    assert lane.tasks.notes == ["Paused: Kesariya - Arijit Singh (Spotify)"]
    assert lane.advanced == 1, "a media command must advance the queue"
    assert lane.current is None


def test_a_command_it_could_not_confirm_ends_unverified_with_the_sentence() -> None:
    lane = run(MediaResult(False, "Opened Spotify search for 'x'. It is not playing yet.", NowPlaying(), path="spotify"))
    assert lane.tasks.status == "unverified"
    assert "not playing yet" in lane.tasks.notes[0]
    assert ("task.unverified" in [kind for kind, _ in lane.emitted])
    assert lane.advanced == 1


def test_a_player_that_cannot_be_opened_is_an_error_and_not_a_silent_done() -> None:
    lane = run(error=OSError("media keys need Windows"))
    assert lane.tasks.status == "stopped"
    assert lane.emitted and lane.emitted[0][0] == "error"
    assert "media" in lane.emitted[0][1]["message"]
    assert lane.advanced == 1


def test_guide_mode_never_changes_playback() -> None:
    lane = run(MediaResult(True, "unused", PLAYING), mode="guide")
    assert lane.router.ran == [], "Guide mode must not reach the transport"
    assert lane.tasks.status == "stopped"
    assert "Guide" in lane.emitted[0][1]["message"]


def test_asking_what_is_playing_is_allowed_in_guide_mode() -> None:
    """Guide never acts, and a read is not an act."""
    router = Router(MediaResult(True, "Playing: Kesariya", PLAYING, path="read"))
    lane = Lane(router, mode="guide")
    asyncio.run(lane.run_media(Task(1, "what is playing"), MediaCommand("now")))
    assert router.ran and router.ran[0].action == "now"
    assert lane.tasks.status == "done"
