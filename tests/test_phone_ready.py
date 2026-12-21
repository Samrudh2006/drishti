"""Waiting for a port that actually accepts, and saying what happened when it does not.

The phone run failed with `ConnectionRefusedError 1225` against a brain that had
printed "listening on 8765". A refused connection is not a diagnosis: the brain
may have died, may have never bound, or may be listening somewhere else. These
tests hold the three answers apart, and hold down the console capture that
replaces "the pairing view did not appear" with what the page actually said.
"""

from __future__ import annotations

import importlib.util
import socket
import sys
from pathlib import Path

import pytest

from drishti.phone import ready

ROOT = Path(__file__).resolve().parents[1]


def load_script(name: str):
    spec = importlib.util.spec_from_file_location(f"script_{name}", ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def listener() -> tuple[socket.socket, int]:
    sock = socket.socket()
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(4)
    return sock, sock.getsockname()[1]


def test_a_port_that_is_already_listening_is_accepted_at_once():
    sock, port = listener()
    timeout_s = 10
    try:
        took = ready.wait_until_listening("127.0.0.1", port, timeout=timeout_s)
    finally:
        sock.close()
    # A fifth of the timeout, so the number moves with it: an open port is answered on the
    # first try, and the assertion says so relative to the wait it is inside.
    assert took < timeout_s / 5, "an open port is accepted on the first try, not after the timeout"


@pytest.fixture
def bound_socket():
    # Keep the port reserved throughout the test. A bound TCP socket only
    # accepts connects after listen(), so no other process can reuse it.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        yield sock, sock.getsockname()[1]


class Clock:
    def __init__(self):
        self.elapsed = 0.0
        self.sleeps = []

    def now(self) -> float:
        return self.elapsed

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.elapsed += seconds


def test_a_port_that_starts_listening_late_is_waited_for(bound_socket):
    sock, port = bound_socket
    clock = Clock()

    def open_after_two_polls(seconds: float) -> None:
        clock.sleep(seconds)
        if len(clock.sleeps) == 2:
            sock.listen(4)

    took = ready.wait_until_listening("127.0.0.1", port, timeout=5, sleep=open_after_two_polls, clock=clock.now)
    assert clock.sleeps == [0.2, 0.2]
    assert took == 0.4


def test_a_brain_that_died_is_reported_with_its_exit_code(bound_socket):
    _sock, port = bound_socket
    clock = Clock()
    with pytest.raises(ready.BrainNotUp) as caught:
        ready.wait_until_listening(
            "127.0.0.1", port, timeout=5, alive=lambda: False, exit_code=lambda: 3, sleep=clock.sleep, clock=clock.now
        )
    assert "exited with code 3" in str(caught.value)
    assert f"127.0.0.1:{port}" in str(caught.value)
    assert clock.sleeps == [], "a known exit must be reported before the next poll"


def test_a_brain_that_is_alive_but_bound_nothing_says_so(bound_socket):
    _sock, port = bound_socket
    clock = Clock()
    with pytest.raises(ready.BrainNotUp) as caught:
        ready.wait_until_listening(
            "127.0.0.1", port, timeout=0.5, alive=lambda: True, sleep=clock.sleep, clock=clock.now
        )
    assert "still running" in str(caught.value)
    assert f"127.0.0.1:{port} in 0.5s" in str(caught.value)
    assert clock.sleeps == pytest.approx([0.2, 0.2, 0.1])


def test_the_exit_code_file_is_read_when_a_supervisor_wrote_one(tmp_path):
    path = tmp_path / "brain.exit"
    assert ready.read_exit_code(path) is None, "nothing written yet"
    path.write_text("3\n", encoding="utf-8")
    assert ready.read_exit_code(path) == 3
    path.write_text("not a number", encoding="utf-8")
    assert ready.read_exit_code(path) is None


def test_the_supervisor_records_the_exit_code_and_passes_it_on(tmp_path):
    record_exit = load_script("record_exit")
    code_file = tmp_path / "brain.exit"
    log = tmp_path / "brain.log"
    code = record_exit.main(
        [
            "--code-file",
            str(code_file),
            "--log",
            str(log),
            "--",
            sys.executable,
            "-c",
            "import sys; print('bound 8765'); sys.exit(3)",
        ]
    )
    assert code == 3
    assert code_file.read_text(encoding="utf-8").strip() == "3"
    assert "bound 8765" in log.read_text(encoding="utf-8")


def test_a_supervisor_that_never_started_writes_the_code_it_could(tmp_path):
    record_exit = load_script("record_exit")
    code_file = tmp_path / "brain.exit"
    code = record_exit.main(["--code-file", str(code_file), "--", str(tmp_path / "no-such-binary")])
    assert code == 127
    assert code_file.read_text(encoding="utf-8").strip() == "127"


def test_a_timeout_reports_the_console_and_the_screenshot(tmp_path):
    proof = load_script("phone_windows_proof")
    console = [
        "console.error: Uncaught TypeError: cannot read properties of null (reading 'textContent')",
        "log: page loaded",
    ]
    shot = tmp_path / "timeout-pairing.png"
    words = proof.diagnose("the pairing view", console, shot)
    assert "the pairing view" in words
    assert "cannot read properties of null" in words
    assert str(shot) in words, "the sentence has to name the picture it took"


def test_the_timeout_screenshot_is_written_even_with_no_console(tmp_path):
    proof = load_script("phone_windows_proof")
    words = proof.diagnose("the app view", [], tmp_path / "timeout-app.png")
    assert "no console output" in words
    assert "timeout-app.png" in words
