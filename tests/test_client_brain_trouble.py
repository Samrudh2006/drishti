"""The three ways a brain fails: what a person reads, and what a script reads.

Each case is proven where it can be proven on this box. The client's own
classification runs against a real refused socket for the first case and against a
scripted socket for the other two, and the entry point is checked for the sentence
it prints and the status it returns.

Unexecuted here: the Windows message box, which is the windowed build's only way to
say a sentence with no console attached. `trouble.say` takes that path only when
`os.name == "nt"` and both streams are None, so on Linux the tests prove the stream
path and the guard, not the box.
"""

from __future__ import annotations

import asyncio
import socket
from pathlib import Path
from typing import Any

import pytest

from drishti.client import __main__ as entry
from drishti.client import trouble
from drishti.client.app import Client


@pytest.fixture(autouse=True)
def _one_sentence_per_process() -> None:
    """The module remembers the last sentence it said; each test starts clean."""
    trouble.reset_said()


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def url(port: int) -> str:
    return f"ws://127.0.0.1:{port}/v1/session"


class FakeBrain:
    """A socket that says what the test scripts, and then closes."""

    def __init__(self, *, says: list[str] | None = None, hang: bool = False) -> None:
        self.says = list(says or [])
        self.hang = hang
        self.sent: list[str] = []
        self.closed = False

    async def recv(self) -> str:
        if self.hang:
            await asyncio.sleep(3600)
        if self.says:
            return self.says.pop(0)
        return ""  # an empty message is how a closed socket reads here

    async def send(self, data: str) -> None:
        self.sent.append(data)

    async def close(self) -> None:
        self.closed = True


def install(monkeypatch: pytest.MonkeyPatch, brain: FakeBrain) -> None:
    import websockets

    async def connect(address: str, **kwargs: object) -> FakeBrain:
        return brain

    monkeypatch.setattr(websockets, "connect", connect)


def created() -> str:
    return '{"type": "session.created", "data": {"brain": "ours"}}'


def task(state: str) -> str:
    return f'{{"type": "task.updated", "data": {{"title": "open Notepad", "state": "{state}"}}}}'


# ------------------------------------------------------------------ the three cases


def test_a_brain_that_is_not_listening_is_named_and_carries_its_own_status() -> None:
    """The first failure a person meets, against a real socket: nothing is listening.

    Before this, the failure arrived as RuntimeError with the sentence buried after a
    type name, and the entry point returned 1 for it, the same 1 as everything else.
    """
    port = free_port()

    async def run() -> trouble.BrainTrouble:
        app = Client(url(port), mode="dry-run", seconds=1)
        with pytest.raises(trouble.BrainTrouble) as caught:
            await app.open(timeout=0.5)
        return caught.value

    exc = asyncio.run(run())
    assert exc.kind == "missing"
    assert exc.status == trouble.EXIT_NO_BRAIN == 4
    assert url(port) in exc.sentence
    assert "drishti serve" in exc.sentence
    assert "did not answer" in exc.sentence


def test_a_brain_that_says_nothing_is_a_silent_brain_and_not_a_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The socket opens and the brain never creates a session: address, wait, next step."""
    install(monkeypatch, FakeBrain(hang=True))
    port = free_port()

    async def run() -> trouble.BrainTrouble:
        app = Client(url(port), mode="dry-run", seconds=1)
        with pytest.raises(trouble.BrainTrouble) as caught:
            await app.open(timeout=0.2)
        return caught.value

    exc = asyncio.run(run())
    assert exc.kind == "silent"
    assert exc.status == trouble.EXIT_BRAIN_SILENT == 5
    assert url(port) in exc.sentence
    assert "said nothing" in exc.sentence


def test_a_brain_that_hangs_up_before_the_session_is_a_failure_not_an_empty_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install(monkeypatch, FakeBrain(says=[]))

    async def run() -> trouble.BrainTrouble:
        app = Client(url(free_port()), mode="dry-run", seconds=1)
        with pytest.raises(trouble.BrainTrouble) as caught:
            await app.open(timeout=1.0)
        return caught.value

    exc = asyncio.run(run())
    assert exc.kind == "died"
    assert exc.status == trouble.EXIT_BRAIN_DIED == 6
    assert "before it created a session" in exc.sentence


def test_a_brain_that_dies_mid_session_is_not_a_success(monkeypatch: pytest.MonkeyPatch) -> None:
    """The bug this fixes: the session existed, the brain went away, the client exited 0.

    The entry point only asked whether a session had been created, and it had, so a
    brain that died with the task still running looked like a finished run.
    """
    install(monkeypatch, FakeBrain(says=[created(), task("running")]))

    async def run() -> trouble.BrainTrouble:
        app = Client(url(free_port()), mode="dry-run", seconds=5)
        with pytest.raises(trouble.BrainTrouble) as caught:
            await app.run()
        return caught.value

    exc = asyncio.run(run())
    assert exc.kind == "died"
    assert exc.status == trouble.EXIT_BRAIN_DIED
    assert "closed the session" in exc.sentence
    assert "unfinished" in exc.sentence


def test_a_brain_that_hangs_up_after_the_last_task_finished_is_an_ending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The guard against a false refusal: a finished task and a closed socket is normal.

    The brain says what it did as its last line goes out and then closes. If that were
    reported as a failure, every clean run would exit 6.
    """
    install(monkeypatch, FakeBrain(says=[created(), task("done")]))

    async def run() -> tuple[str, dict[str, Any]]:
        app = Client(url(free_port()), mode="dry-run", seconds=5)
        report = await app.run()
        return report.closed, report.session

    closed, session = asyncio.run(run())
    assert closed.startswith("done"), closed
    assert session


# ------------------------------------------------------------------ the entry point


@pytest.mark.parametrize(
    "exc",
    [
        trouble.missing(url(1), 3, ConnectionRefusedError(111, "Connection refused")),
        trouble.silent(url(1), 10.0),
        trouble.closed_before_session(url(1)),
        trouble.died(url(1), 4.0, "ConnectionClosedError: no close frame received"),
    ],
    ids=["missing", "silent", "closed-before-session", "died"],
)
def test_the_entry_point_prints_one_sentence_and_returns_the_status(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], exc: trouble.BrainTrouble
) -> None:
    """A script reads the number; a person reads the sentence and nothing else."""

    async def boom(self: Client) -> Any:
        raise exc

    # The entry point arms the watchdog before run(), and run() is what disarms it.
    # With run() replaced by a raise there is nothing to disarm it, and the timer would
    # os._exit the test process minutes later. Disarm it at the source instead: what
    # this test is about is the sentence and the status, not the timer.
    monkeypatch.setattr(Client, "arm_deadline", lambda self: None)
    monkeypatch.setattr(Client, "run", boom)
    code = entry.main(["--url", url(1), "--seconds", "1", "--mode", "dry-run"])
    out = capsys.readouterr()
    said = out.out + out.err
    # The comtypes probe prints a line of its own on Windows ("this thread was already in
    # the MAINSTA apartment; comtypes will be asked to join it"). It is a diagnostic about
    # the test harness, not part of the sentence the entry point prints, and comparing the
    # two wholesale made this test fail on Windows for a line nobody would ever see from
    # the product (run 50876130967, shard 1).
    said = "\n".join(
        line for line in said.splitlines() if "[drishti] this thread was already" not in line
    )
    assert code == exc.status
    assert exc.sentence in said
    assert "RuntimeError" not in said
    assert "Traceback" not in said
    # One line, and the same sentence the panel paints. The client marks a sentence it has
    # already put on the panel with "[drishti] " so the log records what the person saw; the
    # marker is the log's, and the sentence after it is compared exactly, so a second line or
    # a rewritten sentence still fails here.
    assert said.strip() == f"[drishti] {exc.sentence}".strip()


def test_a_failed_open_cancels_the_deadline_so_a_host_process_is_not_killed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The watchdog is armed before the session exists, so it must be disarmed when the
    session never opens. Otherwise a process that hosts the client is os._exit'd by a
    timer for a session that failed a minute earlier."""
    install(monkeypatch, FakeBrain(says=[]))
    app = Client(url(free_port()), mode="dry-run", seconds=30)

    async def run() -> None:
        with pytest.raises(trouble.BrainTrouble):
            await app.run()

    asyncio.run(run())
    timer = app._deadline_timer
    assert timer is not None
    # `is_alive` is still true for the instant between cancel and the thread waking,
    # so the event the timer itself waits on is what says it was disarmed.
    assert timer.finished.is_set()


# ------------------------------------------------------------------ the sentence itself


def test_the_sentence_reaches_a_stream_and_the_box_is_only_for_no_stream(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A console run prints. The message box is the no-console path and it is guarded."""
    boxes: list[str] = []
    monkeypatch.setattr(trouble, "_message_box", lambda text, title: boxes.append(text))

    trouble.say("the brain is not there")
    assert "the brain is not there" in capsys.readouterr().out
    assert boxes == []

    monkeypatch.setattr("sys.stdout", None)
    monkeypatch.setattr("sys.stderr", None)
    trouble.reset_said()  # a fresh process: the same sentence is said again
    trouble.say("the brain is not there")
    assert boxes == ["the brain is not there"]


def test_the_same_sentence_twice_is_one_box_not_two(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two failures that each say their piece would stack two modal boxes, and the
    second is behind the first: a person dismisses one and the process looks stuck."""
    boxes: list[str] = []
    monkeypatch.setattr(trouble, "_message_box", lambda text, title: boxes.append(text))
    monkeypatch.setattr("sys.stdout", None)
    monkeypatch.setattr("sys.stderr", None)
    trouble.say("the brain is not there")
    trouble.say("the brain is not there")
    assert boxes == ["the brain is not there"]
    trouble.say("a different sentence")
    assert boxes == ["the brain is not there", "a different sentence"]


def test_the_sentence_carries_the_code_and_the_meaning_and_no_class_name() -> None:
    """A person quoting a failure needs the code, not the Python class.

    Run 50036665589 put "ConnectionRefusedError: [WinError 1225] The remote computer
    refused the network connection" in the box: the meaning and the code are what
    help, the class name is what makes a message look like a crash.
    """
    from drishti.client import trouble

    refused = OSError("[WinError 1225] The remote computer refused the network connection")
    said = trouble.missing("ws://127.0.0.1:9/v1/session", 3, refused).sentence
    assert "ConnectionRefusedError" not in said and "OSError" not in said, said
    assert "WinError 1225" in said, said
    assert "remote computer refused the network connection" in said.lower(), said
    assert "ws://127.0.0.1:9/v1/session" in said and "drishti serve" in said, said


def test_say_writes_which_path_it_took(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One line says whether the sentence was printed or a box was drawn.

    Without it a check has to infer from the absence of a box whether the box was never
    drawn or drawn and not seen - and the dead-brain check spent weeks reporting the second
    while the first was true, because the child had inherited a console and printed.
    """
    from drishti.client import trouble

    marker = tmp_path / "markers.txt"
    monkeypatch.setenv("DRISHTI_CLIENT_MARKER", str(marker))
    monkeypatch.setattr(trouble, "_message_box", lambda text, title: None)
    trouble.reset_said()

    trouble.say("the brain did not answer")
    lines = marker.read_text(encoding="utf-8").splitlines()
    assert any(line.startswith("path: ") and "stream" in line for line in lines), lines

    marker.write_text("", encoding="utf-8")
    monkeypatch.setattr(trouble.sys, "stdout", None)
    monkeypatch.setattr(trouble.sys, "stderr", None)
    trouble.reset_said()
    trouble.say("the brain did not answer")
    lines = marker.read_text(encoding="utf-8").splitlines()
    assert any(line.startswith("path: no stream, drawing a box") for line in lines), lines


def test_a_null_device_stream_is_not_a_stream_a_person_can_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A PyInstaller windowed build hands the process a TextIOWrapper over NUL.

    That object is not None, so a check for None never fires in a packaged build and the box
    was never drawn for anyone. The packaged run that reached a laptop got silence instead of
    the sentence, which is the failure this module exists to stop.
    """
    from drishti.client import trouble

    marker = tmp_path / "markers.txt"
    monkeypatch.setenv("DRISHTI_CLIENT_MARKER", str(marker))
    drew: list[str] = []
    monkeypatch.setattr(trouble, "_message_box", lambda text, title: drew.append(text))
    trouble.reset_said()

    class NullStream:
        """What PyInstaller hands a windowed build: a real object that swallows every write."""

        name = "nul"

        def write(self, text: str) -> int:
            return len(text)

        def flush(self) -> None:
            return None

    nul = NullStream()
    monkeypatch.setattr(trouble.sys, "stdout", nul)
    monkeypatch.setattr(trouble.sys, "stderr", nul)
    trouble.say("the brain did not answer")

    assert drew == ["the brain did not answer"], "a null-device stream must still draw the box"
    lines = marker.read_text(encoding="utf-8").splitlines()
    assert any(line.startswith("path: no stream, drawing a box") for line in lines), lines
