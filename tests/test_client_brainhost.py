"""The client starts its own brain, and only the brain it shipped with.

Every case here is about a decision the spawn makes before any process is started:
whether the address is loopback, whether something already answers there, and whether
a brain is actually in the same folder as this program. The one case that starts a
real process uses this interpreter as the "brain", so the failure path is exercised
without needing a Windows build.
"""

from __future__ import annotations

import socket
import sys
from pathlib import Path

import pytest

from drishti.client import brainhost, firstrun, trouble
from drishti.client import __main__ as entry


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def url(port: int) -> str:
    return f"ws://127.0.0.1:{port}/v1/session"


def test_a_loopback_address_is_recognised_and_anything_else_is_not() -> None:
    assert brainhost.address("ws://127.0.0.1:8765/v1/session") == ("127.0.0.1", 8765)
    assert brainhost.address("ws://localhost/v1/session") == ("localhost", 80)
    assert brainhost.address("ws://10.0.0.5:8765/v1/session") is None
    assert brainhost.address("wss://brain.example.com/v1/session") is None


def test_something_listening_is_seen_and_nothing_listening_is_not() -> None:
    port = free_port()
    assert brainhost.listening(url(port), timeout=0.2) is False
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", port))
        sock.listen(1)
        assert brainhost.listening(url(port), timeout=0.5) is True


def test_a_source_run_has_no_brain_beside_it() -> None:
    """The developer and CI behaviour must not change: no frozen build, no spawn."""
    assert getattr(sys, "frozen", False) is False
    assert brainhost.beside_client() is None


def test_a_brain_beside_the_client_is_found_in_the_folder_the_spec_builds(tmp_path: Path) -> None:
    exe = tmp_path / "drishti-client.exe"
    exe.write_text("", encoding="utf-8")
    (tmp_path / "drishti").mkdir()
    brain = tmp_path / "drishti" / "drishti.exe"
    brain.write_text("", encoding="utf-8")
    assert brainhost.beside_client(str(exe)) == brain


def test_nothing_is_started_when_a_brain_already_answers() -> None:
    """An already-running brain is used and never touched, so no second one starts."""
    port = free_port()
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", port))
        sock.listen(1)
        assert brainhost.start_if_needed(url(port)) is None


def test_nothing_is_started_for_an_address_that_is_not_loopback() -> None:
    assert brainhost.start_if_needed("ws://10.1.2.3:8765/v1/session") is None


def test_nothing_is_started_when_no_brain_ships_beside_the_program() -> None:
    assert brainhost.start_if_needed(url(free_port())) is None


def test_a_brain_that_dies_at_once_is_reported_with_its_status(tmp_path: Path) -> None:
    """A spawn that cannot run must say so, not wait out the whole timeout."""
    brain = brainhost.HostedBrain(Path(sys.executable), url(free_port()), start_timeout=10)
    with pytest.raises(RuntimeError) as caught:
        brain.start()
    assert "exited with status" in str(caught.value)
    brain.stop()  # idempotent, and nothing is left running


def test_stopping_a_brain_that_never_started_does_nothing() -> None:
    brainhost.HostedBrain(Path("drishti.exe"), url(free_port())).stop()


def test_the_first_run_says_planned_once_and_then_stops_saying_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DRISHTI_STATE_DIR", str(tmp_path / "state"))
    said: list[str] = []
    assert firstrun.say_planned_once(said.append) is True
    assert firstrun.say_planned_once(said.append) is False
    assert said == [firstrun.PLANNED]
    assert "planned" in firstrun.PLANNED
    assert (tmp_path / "state" / "first-run").is_file()


def test_the_entry_point_does_not_start_a_brain_when_asked_not_to(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """--no-spawn means no brain is started, and the exit says there was none.

    The client itself is replaced by one that answers the way a real client does when
    no brain is listening: raising BrainTrouble, which main turns into a sentence and
    a status. Running the real client here started its threads inside the test process,
    and on a Windows runner a thread start racing a collection trapped the interpreter
    ("Windows fatal exception: code 0x80000003") before pytest could print anything -
    so the check about a decision was also a check about the client's thread
    choreography, and a trap in that choreography hid every test after it.
    """
    calls: list[str] = []

    def never(url: str, **kwargs: object) -> None:
        calls.append(url)

    class NoBrainClient:
        def __init__(self, *args: object, **kwargs: object) -> None:
            self.url = str(args[0]) if args else ""

        def arm_deadline(self) -> None:
            return None

        async def run(self) -> object:
            raise trouble.missing(self.url, attempts=1, last=None)

    monkeypatch.setattr(brainhost, "start_if_needed", never)
    # main() imports Client inside the function, so the module it imports from is
    # the seam: patching the entry module would have patched a name it does not have.
    import drishti.client.app as app_module

    monkeypatch.setattr(app_module, "Client", NoBrainClient)
    code = entry.main(["--no-spawn", "--url", url(free_port()), "--seconds", "1", "--mode", "dry-run"])
    assert calls == []
    assert code == trouble.EXIT_NO_BRAIN


def test_a_brain_that_will_not_start_is_one_sentence_and_a_status(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(url: str, **kwargs: object) -> None:
        raise TimeoutError("the brain did not listen on 8765 within 25 s")

    monkeypatch.setattr(brainhost, "start_if_needed", boom)
    code = entry.main(["--url", url(free_port()), "--seconds", "1", "--mode", "dry-run"])
    said = capsys.readouterr().out
    assert code == trouble.EXIT_NO_BRAIN
    assert "brain did not start" in said, said
    # The person who reads this double-clicked an installer. `drishti serve` is not a command
    # in their world, and the panel is where the two things they can do are named.
    assert "drishti serve" not in said, said
    assert "Traceback" not in said
