"""One client per machine: the second launch says so instead of starting a second one.

The lock is a file held for the life of the process, so these tests take it the same way
a second process would: with a second open file description, which is what makes `flock`
refuse. A lock left behind by a killed client must not block every later launch, which is
the other half of the promise.
"""

from __future__ import annotations

import os

import pytest

# The lock is `fcntl.flock` here and `msvcrt.locking` on Windows; these tests exercise
# the POSIX half, and the Windows half is the same shape against a different call.
pytestmark = pytest.mark.skipif(os.name == "nt", reason="this exercises the flock half")
fcntl = pytest.importorskip("fcntl")


def test_the_second_holder_is_refused(tmp_path, monkeypatch) -> None:
    from drishti.client import applog, instance

    monkeypatch.setattr(applog, "path", lambda: tmp_path / "drishti.log")
    assert instance.acquire() is True

    other = open(instance.lock_path(), "a+b")  # noqa: SIM115 - the second client's handle
    try:
        refused = False
        try:
            fcntl.flock(other.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            refused = True
        assert refused, "a second client would have started beside the first"
    finally:
        other.close()
        instance.release()


def test_releasing_lets_the_next_client_in(tmp_path, monkeypatch) -> None:
    from drishti.client import applog, instance

    monkeypatch.setattr(applog, "path", lambda: tmp_path / "drishti.log")
    assert instance.acquire() is True
    instance.release()

    other = open(instance.lock_path(), "a+b")  # noqa: SIM115
    try:
        fcntl.flock(other.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)  # must not raise
    finally:
        other.close()


def test_a_second_call_in_the_same_process_is_the_same_client(tmp_path, monkeypatch) -> None:
    """The lock says one client per machine, not one call to main.

    This was a real red: three of the four cases of the client's brain-trouble test call
    `main` in one process, and the second call was told Drishti was already running, so
    the entry point returned 0 where it owed the trouble status.
    """
    from drishti.client import applog, instance

    monkeypatch.setattr(applog, "path", lambda: tmp_path / "drishti.log")
    try:
        assert instance.acquire() is True
        assert instance.acquire() is True
    finally:
        instance.release()


def test_a_lock_held_on_one_folder_does_not_answer_for_another(tmp_path, monkeypatch) -> None:
    """The regression p37 caused and the family run caught.

    `main` holds its lock for the life of the process, so a test that drives the entry
    point leaves one held. A later test with its own state folder was then told "this
    process already holds it" for a folder it had never locked, and a second client
    could have started beside the first.
    """
    from drishti.client import applog, instance

    monkeypatch.setattr(applog, "path", lambda: tmp_path / "first" / "drishti.log")
    try:
        assert instance.acquire() is True
        monkeypatch.setattr(applog, "path", lambda: tmp_path / "second" / "drishti.log")
        assert instance.lock_path() != tmp_path / "first" / "client.lock"
        assert instance.acquire() is True, "a different folder is a different lock"
        other = open(instance.lock_path(), "a+b")  # noqa: SIM115
        try:
            with pytest.raises(OSError):
                fcntl.flock(other.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            other.close()
    finally:
        instance.release()


def test_an_unwritable_state_folder_does_not_refuse_to_start(tmp_path, monkeypatch) -> None:
    from drishti.client import applog, instance

    monkeypatch.setattr(applog, "path", lambda: tmp_path / "nope" / "deep" / "drishti.log")
    monkeypatch.setattr(instance, "_state_dir", lambda: tmp_path / "nope" / "deep")
    assert instance.acquire() is True
    instance.release()
