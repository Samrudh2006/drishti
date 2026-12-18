"""What the client does with a line, and what it tells the brain back.

The property these tests hold onto: a line the client cannot carry out is
refused, never acknowledged as done. A dry run plans; it does not act and does
not claim to have acted.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from drishti.client.dispatch import Dispatcher


def loop_time() -> float:
    return time.monotonic()


class Recorder:
    """A stand-in desktop that records what it was asked to do."""

    def __init__(self) -> None:
        self.ran: list[dict[str, Any]] = []

    def run(self, cmd: dict[str, Any]) -> dict[str, Any]:
        self.ran.append(cmd)
        return {"via": "recorder", "did": f"ran {cmd['line']}"}


def run(dispatcher: Dispatcher, line: str, **cmd: Any) -> Any:
    return asyncio.run(dispatcher.run({"cmd_id": "1", "line": line, **cmd}))


def test_a_dry_run_plans_the_line_and_posts_nothing() -> None:
    actor = Recorder()
    dispatcher = Dispatcher(actor=actor, mode="dry-run")
    outcome = run(dispatcher, 'open "Notepad"')
    assert outcome.ok
    assert outcome.via == "dry-run"
    assert outcome.observed["planned"] == ['open "Notepad"']
    assert actor.ran == [], "a dry run posted input"


def test_a_drive_session_hands_the_line_to_the_desktop() -> None:
    actor = Recorder()
    dispatcher = Dispatcher(actor=actor, mode="drive")
    outcome = run(dispatcher, 'type "hello"', mode="drive")
    assert outcome.ok and outcome.via == "recorder"
    assert actor.ran == [{"line": 'type "hello"', "mode": "drive"}]


def test_a_client_with_no_desktop_refuses_instead_of_pretending() -> None:
    outcome = run(Dispatcher(mode="drive"), 'open "Notepad"', mode="drive")
    assert not outcome.ok
    assert outcome.error.startswith("no_target_app")
    assert "no desktop" in outcome.error


def test_a_line_that_cannot_be_read_is_refused_as_a_bad_command() -> None:
    outcome = run(Dispatcher(actor=Recorder(), mode="drive"), "teleport 1 2", mode="drive")
    assert not outcome.ok
    assert outcome.error.startswith("bad_command")


def test_a_desktop_that_raises_becomes_a_refusal_not_a_success() -> None:
    class Broken:
        def run(self, cmd: dict[str, Any]) -> dict[str, Any]:
            raise RuntimeError("the window went away")

    outcome = run(Dispatcher(actor=Broken(), mode="drive"), "press return", mode="drive")
    assert not outcome.ok
    assert "the window went away" in outcome.error


def test_an_element_line_is_refused_while_we_cannot_act_on_elements() -> None:
    actor = Recorder()
    dispatcher = Dispatcher(actor=actor, mode="drive", supports_elements=False)
    outcome = run(dispatcher, "press #2", mode="drive", element={"table": "t1", "n": 2})
    assert not outcome.ok
    assert outcome.error.startswith("off_target_element")
    assert actor.ran == [], "an element was acted on by a point"


def test_an_element_line_without_its_element_is_a_bad_command() -> None:
    outcome = run(Dispatcher(actor=Recorder(), mode="drive"), "press #2", mode="drive")
    assert not outcome.ok
    assert outcome.error.startswith("bad_command")


def test_drawing_is_refused_while_there_is_no_drawing_layer() -> None:
    outcome = run(Dispatcher(actor=Recorder(), mode="drive"), 'box 1 2 3 4 "here"', mode="drive")
    assert not outcome.ok
    assert outcome.error.startswith("draw_paused")


def test_the_lines_that_post_nothing_are_acknowledged() -> None:
    outcome = run(Dispatcher(mode="drive"), "done", mode="drive")
    assert outcome.ok and outcome.via == "noop"


def test_a_wait_really_waits_and_posts_nothing() -> None:
    outcome = run(Dispatcher(mode="drive"), "wait 60", mode="drive")
    assert outcome.ok and "waited 60" in outcome.did


class SlowActor(Recorder):
    """A desktop that takes its time, the way a real one does while it types.

    `DesktopActor._type` sends the line with one `SendInput` and then polls the window
    until it holds the text, so a single `run` call holds the thread for as long as the
    desktop needs - measured at more than a second on the Windows runner.
    """

    def __init__(self, seconds: float) -> None:
        super().__init__()
        self.seconds = seconds

    def run(self, cmd: dict[str, Any]) -> dict[str, Any]:
        import time

        time.sleep(self.seconds)
        return super().run(cmd)


def test_the_loop_answers_while_a_line_is_being_carried_out() -> None:
    """The session's socket is served by this same loop, so a line must not own it.

    This is the bug the Windows lanes kept reporting as `1011 keepalive ping timeout`:
    the client typed a line on the loop thread, the loop could not answer the socket's
    keepalive, and the connection died mid-type. The same block is why a read-back saw
    one character of seventy-eight. Counting ticks is not enough - the loop ticks freely
    before the desktop is called - so the number below is the longest the loop went
    without running while the line was in flight.
    """
    actor = SlowActor(seconds=0.6)
    dispatcher = Dispatcher(actor=actor, mode="drive")

    async def scenario() -> float:
        beats: list[float] = []
        done = False

        async def beat() -> None:
            while not done:
                beats.append(loop_time())
                await asyncio.sleep(0.02)

        task = asyncio.create_task(beat())
        outcome = await dispatcher.run({"cmd_id": "1", "line": 'type "hello"', "mode": "drive"})
        beats.append(loop_time())
        done = True
        await task
        assert outcome.ok, outcome.error
        return max(later - earlier for earlier, later in zip(beats, beats[1:]))

    longest = asyncio.run(scenario())
    assert longest <= 0.25, (
        f"the loop went {longest:.2f}s without running while a 0.6s line was carried out, so the "
        "line owns the loop the session's socket is served by; the desktop call has to leave the "
        "loop free, and a longer keepalive is not the fix"
    )
