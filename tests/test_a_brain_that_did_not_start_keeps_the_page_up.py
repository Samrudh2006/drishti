"""A brain that will not start leaves the page open, with something to press.

The installed client used to paint the sentence on the pill, hold it eight seconds and exit,
which is an eye that says something and then disappears - and a person with nothing to press.
The page stays up instead, says it, offers Try again and Quit, and the sentence is written for
somebody who double-clicked an installer: no `drishti serve`, no address, no traceback.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from drishti.client import __main__ as entry
from drishti.client import setup as first_page
from drishti.client import trouble


class Page:
    """A stand-in for the setup server: it only has to be openable."""

    def __init__(self) -> None:
        self.opened = 0

    def stop(self) -> None:
        return


def an_args(tmp_path: Path) -> Any:
    return SimpleNamespace(url="ws://127.0.0.1:8765/v1/session", log=str(tmp_path / "drishti.log"), no_spawn=False)


def until(condition: Any, seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return condition()


def test_the_sentence_is_written_for_the_person_who_double_clicked(tmp_path: Path) -> None:
    said = trouble.failed_to_start("ws://127.0.0.1:8765/v1/session", "TimeoutError: no listen", "/x/drishti.log")
    assert "brain did not start" in said.sentence, said.sentence
    assert "Try again" in said.sentence, said.sentence
    assert "Start menu" in said.sentence, said.sentence
    for jargon in ("drishti serve", "ws://", "TimeoutError", "/x/drishti.log"):
        assert jargon not in said.sentence, f"{jargon!r} reached a sentence written for a person: {said.sentence}"


def test_two_attempts_before_the_person_is_asked(monkeypatch: Any, tmp_path: Path) -> None:
    calls: list[int] = []

    def never(url: str, **kwargs: Any) -> None:
        calls.append(1)
        raise TimeoutError("the brain did not listen within 25 s")

    monkeypatch.setattr("drishti.client.brainhost.start_if_needed", never)
    monkeypatch.setattr(entry.time, "sleep", lambda _s: None)
    reading: dict[str, Any] = {}
    quit_now = threading.Event()
    quit_now.set()  # the person quits at the first page, so this returns
    page = Page()
    hosted, gave_up = entry._start_the_brain(
        an_args(tmp_path),
        None,
        page,
        lambda: True,
        reading,
        threading.Event(),
        quit_now,
        backoff=0.0,
    )
    assert gave_up is True and hosted is None
    assert len(calls) == 2, f"the brain was started {len(calls)} times, not twice"
    assert reading["running"] is False
    assert "brain did not start" in reading["sentence"], reading
    assert "the brain did not listen" in reading["details"], reading
    assert str(tmp_path / "drishti.log") in reading["details"], reading


def test_try_again_starts_it_once_more_and_the_page_goes_on(monkeypatch: Any, tmp_path: Path) -> None:
    calls: list[int] = []

    def sometimes(url: str, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) <= 2:
            raise TimeoutError("not yet")
        return "the brain"

    monkeypatch.setattr("drishti.client.brainhost.start_if_needed", sometimes)
    monkeypatch.setattr(entry.time, "sleep", lambda _s: None)
    reading: dict[str, Any] = {}
    again = threading.Event()
    quit_now = threading.Event()
    page = Page()
    result: dict[str, Any] = {}

    def open_page() -> bool:
        page.opened += 1
        return True

    def run() -> None:
        result["got"] = entry._start_the_brain(
            an_args(tmp_path), None, page, open_page, reading, again, quit_now, backoff=0.0
        )

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    # The page is up and the person can see the sentence before they press anything.
    assert until(lambda: reading.get("running") is False), reading
    assert until(lambda: page.opened == 1), "the page was not opened for the person"
    again.set()
    thread.join(5.0)
    assert result["got"] == ("the brain", False), result
    assert reading["running"] is True
    assert len(calls) == 3, calls


def test_quit_ends_the_wait_when_there_is_no_session() -> None:
    quit_now = threading.Event()
    assert entry._quit_from_setup({"quit": lambda: entry._ask_quit(quit_now)}) is True
    assert quit_now.is_set(), "the panel's Quit did nothing with no session to end"


def test_the_page_reads_the_brain_and_asks_for_another_go() -> None:
    asked: list[int] = []
    server = first_page.SetupServer(
        brain=lambda: {"known": True, "running": False, "sentence": "it did not start", "details": "Details: x"},
        retry_brain=lambda: asked.append(1) or True,
    )
    try:
        state = server.state()
        assert state["brain"]["running"] is False, state["brain"]
        assert state["brain"]["details"] == "Details: x"
        assert server.retry_brain() == {"asked": True}
        assert asked == [1]
    finally:
        server.stop()


def test_a_launch_with_no_brain_of_its_own_claims_nothing() -> None:
    server = first_page.SetupServer()
    try:
        assert server.state()["brain"]["known"] is False
        assert server.retry_brain()["asked"] is False
    finally:
        server.stop()


def test_the_page_carries_the_card_and_the_press() -> None:
    from drishti.client import setup_page

    assert 'id="card-brain"' in setup_page.PAGE
    assert 'id="braintry"' in setup_page.PAGE
    assert "/api/brain/retry" in setup_page.PAGE
    assert 'id="quit"' in setup_page.PAGE, "a client that cannot work still has to be closable"


class Panel:
    """A pill that accepts a sentence: the case where `trouble.say` is not called for us."""

    def say(self, _sentence: str) -> bool:
        return True


def test_a_page_that_cannot_open_still_says_the_sentence(monkeypatch: Any, tmp_path: Path) -> None:
    """No browser to open the page in: the box is the only thing a person can read.

    The give-up path painted the pill for zero seconds, could not open the page, and
    returned status 4 - nothing on screen, and no line anywhere saying so. That is what
    `client_dead_brain_check.py` found on run 51045735625: no dialog, no marker, status 4.
    """
    said: list[str] = []

    def never(url: str, **kwargs: Any) -> None:
        raise TimeoutError("the brain did not listen within 25 s")

    monkeypatch.setattr("drishti.client.brainhost.start_if_needed", never)
    monkeypatch.setattr(entry.time, "sleep", lambda _s: None)
    monkeypatch.setattr(trouble, "say", said.append)

    hosted, gave_up = entry._start_the_brain(
        an_args(tmp_path),
        Panel(),
        Page(),
        lambda: False,  # the page could not be opened
        {},
        threading.Event(),
        threading.Event(),
        backoff=0.0,
    )

    assert gave_up is True and hosted is None
    assert said, "nothing was said on a machine with no page to open"
    assert "brain did not start" in said[0], said


def test_a_quit_after_the_page_says_it_too(monkeypatch: Any, tmp_path: Path) -> None:
    """A page that "opened" is not proof a person saw it.

    On a machine with no browser `webbrowser.open` can answer True and show nothing, and
    the quit that follows ends the process with status 4. Run 51047424805 reached that
    path: no dialog, no marker, status 4.
    """
    said: list[str] = []

    def never(url: str, **kwargs: Any) -> None:
        raise TimeoutError("the brain did not listen within 25 s")

    monkeypatch.setattr("drishti.client.brainhost.start_if_needed", never)
    monkeypatch.setattr(entry.time, "sleep", lambda _s: None)
    monkeypatch.setattr(trouble, "say", said.append)
    quit_now = threading.Event()
    quit_now.set()

    hosted, gave_up = entry._start_the_brain(
        an_args(tmp_path),
        Panel(),
        Page(),
        lambda: True,  # the page reported as opened
        {},
        threading.Event(),
        quit_now,
        backoff=0.0,
    )

    assert gave_up is True and hosted is None
    assert said, "the run gave up with nothing said"
    assert "brain did not start" in said[0], said
