"""Agent CLIs signed in on this machine: what their status output means.

The module runs another program's status command and turns its answer into one
category. Nothing here runs a CLI: the classifiers are pure, and the one function
that would run something is fed a fake.

The module is named once, so pointing ACCOUNTS at our module runs the same tests.
"""

from __future__ import annotations

import importlib
import os
from pathlib import Path
from typing import Any

import pytest

ACCOUNTS = os.environ.get("DRISHTI_ACCOUNTS_MODULE", "drishti.accounts")


def accounts() -> Any:
    return importlib.import_module(ACCOUNTS)


# ---------------------------------------------------------------- the categories


def test_the_categories_are_the_six_a_doctor_line_can_show() -> None:
    m = accounts()
    assert (m.SIGNED_IN, m.API_KEY_ONLY, m.SIGNED_OUT, m.UNKNOWN, m.TIMED_OUT, m.MISSING) == (
        "signed-in",
        "api-key-only",
        "signed-out",
        "unknown",
        "timed-out",
        "missing",
    )
    assert m.TIMEOUT == 5.0
    assert m.LIMIT == 64 * 1024


# --------------------------------------------------------------- codex's answer


@pytest.mark.parametrize(
    ("code", "text", "state"),
    [
        (0, "Logged in as sam@example.com using ChatGPT", "signed-in"),
        (0, "logged in with ChatGPT", "signed-in"),
        (0, "Signed in with an API key", "api-key-only"),
        (1, "not logged in", "signed-out"),
        (1, "Logged in as sam@example.com using ChatGPT", "signed-out"),
        (0, "something else entirely", "unknown"),
    ],
)
def test_a_codex_answer_is_classified(code: int, text: str, state: str) -> None:
    assert accounts()._classify_codex(code, text) == state


def test_a_non_zero_exit_is_never_signed_in() -> None:
    """The exit code wins over what the text says."""
    assert accounts()._classify_codex(2, "Logged in with ChatGPT") == "signed-out"


# -------------------------------------------------------------- claude's answer


@pytest.mark.parametrize(
    ("text", "state"),
    [
        ('{"loggedIn": true}', "signed-in"),
        ('noise before {"loggedIn": false} noise after', "signed-out"),
        ('{"loggedIn": "yes"}', "unknown"),
        ("{}", "unknown"),
        ("not json at all", "unknown"),
        ("", "unknown"),
    ],
)
def test_a_claude_answer_is_read_from_its_json(text: str, state: str) -> None:
    assert accounts()._classify_claude(0, text) == state


def test_a_claude_failure_is_not_signed_in() -> None:
    assert accounts()._classify_claude(1, '{"loggedIn": true}') == "signed-out"


def test_an_exit_code_is_the_whole_answer_for_the_cli_that_has_nothing_else() -> None:
    assert accounts()._classify_exit(0, "") == "signed-in"
    assert accounts()._classify_exit(1, "whatever") == "signed-out"


# ---------------------------------------------------------------- what is known


def test_the_three_clis_and_what_using_each_one_means() -> None:
    m = accounts()
    by_id = {cli.id: cli for cli in m.CLIS}
    assert set(by_id) == {"codex", "claude", "antigravity"}
    assert by_id["codex"].args == ("login", "status")
    assert by_id["claude"].args == ("auth", "status")
    assert by_id["antigravity"].args == ("login", "--status")
    assert by_id["antigravity"].binary == "agy"
    assert "chatgpt:" in by_id["codex"].route
    assert "API key" in by_id["claude"].route, "a Claude plan may not be used by another app"
    assert "no Antigravity route yet" in by_id["antigravity"].route


def test_the_only_environment_a_cli_keeps_is_where_it_stores_its_own_settings() -> None:
    assert accounts()._CONFIG_VARS == ("CLAUDE_CONFIG_DIR",)


# ------------------------------------------------------------------ the summary


def test_the_summary_says_what_is_signed_in_and_what_that_buys() -> None:
    lines = accounts().summary({"codex": "signed-in", "claude": "api-key-only", "antigravity": "signed-out"})
    assert lines == [
        "ChatGPT (codex): signed in; use provider chatgpt: (no API key)",
        "Claude (claude): signed in with an API key",
        "Antigravity (agy): not signed in",
    ]


def test_a_cli_that_is_missing_or_silent_says_so_in_words() -> None:
    lines = accounts().summary({"codex": "missing", "claude": "timed-out", "antigravity": "unknown"})
    assert lines == [
        "ChatGPT (codex): not found",
        "Claude (claude): no answer within 5 s",
        "Antigravity (agy): sign-in state unknown",
    ]


def test_a_cli_the_caller_says_nothing_about_counts_as_missing() -> None:
    assert accounts().summary({})[0] == "ChatGPT (codex): not found"


# --------------------------------------------------------------- the checks


def test_a_cli_that_cannot_be_found_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    m = accounts()
    monkeypatch.setattr(m, "find", lambda cli, env=None, home=None: None)
    assert m.check(m.CLIS[0], env={}, home=Path("/tmp")) == "missing"


def test_a_status_command_that_never_answers_is_timed_out(monkeypatch: pytest.MonkeyPatch) -> None:
    m = accounts()
    monkeypatch.setattr(m, "find", lambda cli, env=None, home=None: "/usr/local/bin/codex")
    monkeypatch.setattr(m, "run_status", lambda argv, env, cwd, timeout=None: None)
    assert m.check(m.CLIS[0], env={}, home=Path("/tmp")) == "timed-out"


def test_a_status_command_that_answers_is_classified(monkeypatch: pytest.MonkeyPatch) -> None:
    m = accounts()
    monkeypatch.setattr(m, "find", lambda cli, env=None, home=None: "/usr/local/bin/claude")
    monkeypatch.setattr(m, "run_status", lambda argv, env, cwd, timeout=None: (0, '{"loggedIn": true}'))
    assert m.check(m.CLIS[1], env={}, home=Path("/tmp")) == "signed-in"


def test_the_status_command_runs_in_the_home_folder_without_api_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The CLI keeps its own state; the environment it gets is the trimmed one."""
    m = accounts()
    seen: dict[str, Any] = {}

    def fake_run(argv: list[str], env: dict[str, str], cwd: str, timeout: float = 0.0) -> tuple[int, str]:
        seen.update(argv=argv, env=env, cwd=cwd, timeout=timeout)
        return 0, "Logged in as someone@example.com using ChatGPT"

    monkeypatch.setattr(m, "find", lambda cli, env=None, home=None: "/opt/codex")
    monkeypatch.setattr(m, "run_status", fake_run)
    env = {"PATH": "/usr/bin", "CLAUDE_CONFIG_DIR": "/tmp/claude", "OPENAI_API_KEY": "sk-should-not-travel"}
    assert m.check(m.CLIS[0], env=env, home=Path("/home/someone")) == "signed-in"
    assert seen["argv"][0] == "/opt/codex"
    assert seen["argv"][1:] == ["login", "status"]
    assert seen["cwd"] == str(Path("/home/someone")), "the cwd is the home path in this platform's own spelling"


def test_every_cli_is_asked_at_once_and_a_silent_one_does_not_stall_the_rest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    m = accounts()

    def fake_check(cli: Any, env: Any = None, home: Any = None, timeout: float = 0.0) -> str:
        return {"codex": "signed-in", "claude": "timed-out"}.get(cli.id, "signed-in")

    monkeypatch.setattr(m, "check", fake_check)
    found = m.detect(env={}, home=Path("/tmp"))
    assert found == {"codex": "signed-in", "claude": "timed-out", "antigravity": "signed-in"}


def test_a_cli_that_never_answers_is_reported_rather_than_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    """A check that raises dies in its own thread; detect must still say
    something about that CLI rather than leave it out of the answer."""
    import threading

    m = accounts()

    def broken(cli: Any, env: Any = None, home: Any = None, timeout: float = 0.0) -> str:
        raise OSError("the status command could not be started")

    monkeypatch.setattr(m, "check", broken)
    monkeypatch.setattr(threading, "excepthook", lambda args: None)  # the thread dies; that is the point
    found = m.detect(clis=(m.CLIS[0],), env={}, home=Path("/tmp"), timeout=0.01)
    assert found == {"codex": "timed-out"}, "a check that blew up is reported as timed out, not lost"
