"""Which calls read this machine's element tree.

The reader needs to know whether the screen it would read is on this machine.
`Session.local` answers a different question - "is a client attached at all" - and
the setup the product ships is a packaged client talking to its own brain over
loopback, where `local` is False. Gating the read on `local` skipped it there, which
is the shape of the `elements: 0` reports: the reader was never asked.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from drishti.config import Config
from drishti.server.session import Session


class Ws:
    def __init__(self, peer: Any) -> None:
        self.remote_address = peer


def session(tmp_path: Path, ws: Any = None) -> Session:
    cfg = Config()
    cfg.data_dir = str(tmp_path / "data")
    cfg.runs_dir = str(tmp_path / "runs")
    (tmp_path / "data").mkdir()
    (tmp_path / "runs").mkdir()
    return Session(cfg, ws=ws)


def test_an_embedded_brain_reads_its_own_screen(tmp_path: Path) -> None:
    s = session(tmp_path)
    assert s.local is True and s.same_machine is True
    assert s._reads_own_screen("observe") is True


def test_a_client_on_this_machine_reads_this_machine_screen(tmp_path: Path) -> None:
    """The shipped setup: a packaged client over loopback, where local is False."""
    s = session(tmp_path, Ws(("127.0.0.1", 51000)))
    assert s.local is False and s.same_machine is True
    for op in ("observe", "run_task", "act", "decide"):
        assert s._reads_own_screen(op) is True, op


def test_a_client_elsewhere_does_not_read_this_machine_screen(tmp_path: Path) -> None:
    s = session(tmp_path, Ws(("203.0.113.9", 51000)))
    assert s.same_machine is False
    assert s._reads_own_screen("observe") is False


def test_only_the_calls_that_need_a_table_read_it(tmp_path: Path) -> None:
    s = session(tmp_path)
    for op in ("notes", "status", "task.stop", "skills"):
        assert s._reads_own_screen(op) is False, op


def test_the_call_path_asks_for_the_table_when_the_client_is_on_this_machine(tmp_path: Path) -> None:
    """The behavioural half: a loopback client's `observe` must ask the reader.

    Everything after the gate - encoding the frame, the table itself - is another
    module's subject, so a failure past the gate is swallowed here on purpose; what
    is pinned is that the read was attempted at all, which on the shipped setup it
    was not.
    """
    import asyncio

    s = session(tmp_path, Ws(("127.0.0.1", 51000)))
    asked: list[int] = []
    s.refresh_elements = lambda: asked.append(1)  # type: ignore[method-assign]
    s.start_capture = lambda *_a, **_k: None  # type: ignore[method-assign]

    class Frame:
        jpeg = b"\xff\xd8\xff\xd9"
        width = 640
        height = 360
        t = 0.0
        seq = 1

    async def wait_first() -> bool:
        return True

    s.ring.wait_first = wait_first  # type: ignore[method-assign]
    s.ring.newest = lambda: Frame()  # type: ignore[method-assign]
    try:
        asyncio.run(s.call("observe"))
    except Exception:
        pass
    assert asked == [1], "a client on this machine still gets no element table"
