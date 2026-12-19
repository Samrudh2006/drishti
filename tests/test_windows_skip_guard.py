"""The guard that makes a Windows skip on Windows a failure, checked anywhere.

The guard itself only fires on a Windows runner, which is the one place we cannot
run it here. So its decision is a function of a report and the platform, and this
file exercises both sides of that: a Windows run that skipped a Windows test must
end as a failure naming it, and a Linux run must record nothing whatever it
skipped.
"""

from __future__ import annotations

import sys
import types

import pytest

from tests import conftest


def report(nodeid: str, *, skipped: bool, keywords: set[str], reason: str = "") -> types.SimpleNamespace:
    return types.SimpleNamespace(
        nodeid=nodeid,
        skipped=skipped,
        keywords={k: 1 for k in keywords},
        longrepr=reason,
    )


def windows_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(conftest.sys, "platform", "win32")


def linux_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(conftest.sys, "platform", "linux")


def clear() -> None:
    conftest.SKIPPED_WINDOWS_TESTS.clear()


def session() -> types.SimpleNamespace:
    """The two things `pytest_sessionfinish` reads: the exit status and the audit stash.

    The hook also asks the session for the thread audit, which lives in the config's
    stash. A real pytest session always has one; a stand-in has to carry it, or the
    guard under test trips over the stub instead of the thing it checks.
    """
    return types.SimpleNamespace(
        exitstatus=pytest.ExitCode.OK,
        config=types.SimpleNamespace(stash=types.SimpleNamespace(get=lambda *_args: None)),
    )


def test_a_skipped_windows_marked_test_is_recorded_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    windows_platform(monkeypatch)
    clear()
    conftest.pytest_runtest_logreport(report("tests/test_x.py::t", skipped=True, keywords={"windows"}))
    assert conftest.SKIPPED_WINDOWS_TESTS == ["tests/test_x.py::t"]


def test_a_skip_that_says_it_needs_windows_is_recorded_even_without_the_marker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    windows_platform(monkeypatch)
    clear()
    conftest.pytest_runtest_logreport(
        report("tests/test_y.py::t", skipped=True, keywords=set(), reason="Skipped: needs Windows")
    )
    assert conftest.SKIPPED_WINDOWS_TESTS == ["tests/test_y.py::t"]


def test_a_skip_for_another_reason_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    windows_platform(monkeypatch)
    clear()
    conftest.pytest_runtest_logreport(
        report("tests/test_z.py::t", skipped=True, keywords=set(), reason="no Chromium on this machine")
    )
    assert conftest.SKIPPED_WINDOWS_TESTS == []


def test_a_passing_windows_test_records_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    windows_platform(monkeypatch)
    clear()
    conftest.pytest_runtest_logreport(report("tests/test_x.py::t", skipped=False, keywords={"windows"}))
    assert conftest.SKIPPED_WINDOWS_TESTS == []


def test_off_windows_nothing_is_recorded_whatever_was_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    linux_platform(monkeypatch)
    clear()
    conftest.pytest_runtest_logreport(
        report("tests/test_x.py::t", skipped=True, keywords={"windows"}, reason="needs Windows")
    )
    assert conftest.SKIPPED_WINDOWS_TESTS == [], "a Linux run proves nothing either way, so it says nothing"


def test_the_session_fails_and_names_the_tests_when_one_was_skipped(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    windows_platform(monkeypatch)
    clear()
    conftest.SKIPPED_WINDOWS_TESTS.extend(["tests/test_x.py::one", "tests/test_x.py::two"])
    fake = session()
    conftest.pytest_sessionfinish(fake, pytest.ExitCode.OK)
    assert fake.exitstatus == pytest.ExitCode.TESTS_FAILED
    out = capsys.readouterr().out
    assert "tests/test_x.py::one" in out and "tests/test_x.py::two" in out
    clear()


def test_the_session_is_left_alone_when_nothing_windows_was_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    windows_platform(monkeypatch)
    clear()
    fake = session()
    conftest.pytest_sessionfinish(fake, pytest.ExitCode.OK)
    assert fake.exitstatus == pytest.ExitCode.OK


def test_a_linux_session_is_never_turned_into_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    linux_platform(monkeypatch)
    clear()
    conftest.SKIPPED_WINDOWS_TESTS.append("tests/test_x.py::one")
    fake = session()
    conftest.pytest_sessionfinish(fake, pytest.ExitCode.OK)
    assert fake.exitstatus == pytest.ExitCode.OK
    clear()


def test_the_real_platform_is_what_the_guard_reads() -> None:
    """No monkeypatching: this is the machine the suite is running on."""
    assert conftest.sys is sys
