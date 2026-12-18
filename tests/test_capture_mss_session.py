"""One display connection per capturing thread, and a broken one replaced.

The mss backend used to open a connection for every grab and close it again. That is
the expensive half of a grab - 2.95 ms against 0.32 ms on the same frame here - and it
was paid on every frame the product captured. These tests hold the two things that
change makes load-bearing: the connection is opened once per thread, and a grab that
fails because the connection died is retried once on a fresh one instead of leaving
capture broken for the rest of the run.
"""

from __future__ import annotations

import threading

import pytest
from PIL import Image

from drishti.capture import backends


class FakeMSS:
    """An mss stand-in that counts opens and can be made to fail."""

    opens = 0
    grabs = 0
    # How many of the next grabs fail, then heal: a connection that died and a
    # fresh one that works is exactly the case the retry exists for.
    fail_next = 0

    def __init__(self) -> None:
        type(self).opens += 1
        self.closed = False

    def grab(self, region: dict[str, int]) -> object:
        type(self).grabs += 1
        if type(self).fail_next > 0:
            type(self).fail_next -= 1
            raise OSError("the display connection went away")
        return Shot()

    def close(self) -> None:
        self.closed = True

    def __enter__(self) -> "FakeMSS":
        return self

    def __exit__(self, *exc: object) -> bool:
        self.close()
        return False


class Shot:
    size = (4, 3)
    raw = bytes(4 * 3 * 4)


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> type[FakeMSS]:
    FakeMSS.opens = 0
    FakeMSS.grabs = 0
    FakeMSS.fail_next = 0
    monkeypatch.setattr(backends, "downscale", lambda img, edge: img)
    return FakeMSS


def backend() -> backends.MSSBackend:
    made = backends.MSSBackend()
    made._mss = FakeMSS  # type: ignore[assignment]
    return made


def test_a_second_grab_reuses_the_connection_the_first_one_opened(fake: type[FakeMSS]) -> None:
    grabber = backend()
    for _ in range(5):
        grabber.grab(display(), 960)
    assert fake.opens == 1, "the display connection was opened again for a grab on the same thread"
    assert fake.grabs == 5


def test_each_thread_gets_its_own_connection(fake: type[FakeMSS]) -> None:
    """An mss object is thread-affine on Windows: two threads must not share one."""
    grabber = backend()
    grabber.grab(display(), 960)
    other = threading.Thread(target=lambda: grabber.grab(display(), 960))
    other.start()
    other.join()
    assert fake.opens == 2
    assert fake.grabs == 2


def test_a_dead_connection_is_dropped_and_the_grab_retried_once(fake: type[FakeMSS]) -> None:
    grabber = backend()
    grabber.grab(display(), 960)
    fake.fail_next = 1
    image = grabber.grab(display(), 960)
    assert isinstance(image, Image.Image)
    assert fake.opens == 2, "the connection that failed was not replaced"
    assert fake.grabs == 3


def test_a_connection_that_fails_twice_raises_instead_of_looping(fake: type[FakeMSS]) -> None:
    grabber = backend()
    grabber.grab(display(), 960)

    class AlwaysFails(FakeMSS):
        def grab(self, region: dict[str, int]) -> object:
            type(self).grabs += 1
            raise OSError("the display is gone")

    grabber._mss = AlwaysFails  # type: ignore[assignment]
    grabber.close()
    with pytest.raises(OSError):
        grabber.grab(display(), 960)
    # One successful grab, then two attempts for the failing call: the kept
    # connection and the one retry. A loop would be more.
    assert AlwaysFails.grabs == 3, "the retry must be one retry, not a loop"


def test_close_releases_the_connection_and_the_next_grab_opens_one(fake: type[FakeMSS]) -> None:
    grabber = backend()
    grabber.grab(display(), 960)
    grabber.close()
    grabber.grab(display(), 960)
    assert fake.opens == 2


def display() -> object:
    from drishti.engine.types import DisplayGeometry

    return DisplayGeometry(display_id=0, x=0.0, y=0.0, width_pt=8.0, height_pt=6.0, scale=1.0, is_main=True)
