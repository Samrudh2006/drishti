"""When the page cannot reach Drishti, it says one thing, and it says it about this build.

Two defects in one sentence. It named a Start entry, which a source install does not
have - the same frozen-only assumption as an `.exe` path or a `winget` line, and the
person most likely to read it is the one who installed from source an hour ago. And it
lived in two places: the first card said "Can't reach Drishti, open it from Start" while
the first-task area said "The task session is still starting" about the same condition,
which is two places disagreeing about one fact.

So: the sentence is written once, on the server, where `sys.frozen` is known
(`setup.reconnect`, the same test `client.__main__._is_installed` uses). The page renders
it in both places, and offers the move that actually reconnects - Retry - instead of
"close this window".
"""

from __future__ import annotations

import sys

import pytest

from drishti.client import setup, setup_page


def test_a_source_install_is_never_sent_to_a_menu_it_does_not_have(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(sys, "frozen", raising=False)
    said = setup.reconnect()
    assert said["installed"] is False
    assert "from Start" not in said["sentence"], said["sentence"]
    assert said["command"] == "run.bat", "a checkout is started by run.bat, and nothing said so"
    assert "from Start" not in said["restart"], said["restart"]


def test_an_installed_build_may_name_the_start_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    said = setup.reconnect()
    assert said["installed"] is True
    assert "from Start" in said["sentence"]
    assert said["command"] == "", "an installed build has nothing to type"


def test_the_page_writes_no_unreachable_sentence_of_its_own() -> None:
    """One place for the sentence: the server's. The page must not carry a copy."""
    page = setup_page.PAGE
    assert "open Drishti from Start" not in page
    assert "open it from Start" not in page
    # Ollama's own Start entry is Ollama's, not ours: its installer makes one.
    assert "Open Ollama from Start" in page


def test_the_page_uses_that_one_sentence_in_both_places() -> None:
    page = setup_page.PAGE
    assert page.count("sayUnreachable()") >= 2, "the poll and the press must both use it"
    assert 't.status === "unreachable"' in page, "the first-task area still says 'still starting' for this"
    assert "restartSentence()" in page, "the restart sentence has the same frozen-only problem"


def test_the_person_is_given_a_move_that_reconnects() -> None:
    page = setup_page.PAGE
    assert 'id="retry"' in page
    assert "$(\"retry\").onclick" in page, "the button is there and does nothing"
    assert "await load()" in page, "Retry must actually poll again"


def test_the_state_carries_the_sentence_so_the_page_never_invents_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(sys, "frozen", raising=False)
    panel = setup.SetupServer(cfg=None, token="t")
    said = panel.state()["reconnect"]
    assert said["installed"] is False
    assert said["sentence"].endswith("press Retry:")


def test_run_tries_the_connection_before_it_gives_up() -> None:
    """A press while disconnected reconnects first: the brain may have just been started."""
    page = setup_page.PAGE
    run = page[page.index('$("run").onclick'):]
    run = run[: run.index("const ask = $")]
    assert "await load()" in run, "Run it does not try the connection first"
    assert "if (unreachable) return" in run, "and it must stop if the connection is still down"


def test_no_spinner_for_a_check_that_is_not_running() -> None:
    """While unreachable, the voice line must not read as a check in progress."""
    page = setup_page.PAGE
    say = page[page.index("function sayUnreachable"):]
    say = say[: say.index("async function load()")]
    assert 'text("voiceroute"' in say and 'text("hotkeyvoice"' in say
    assert "cannot be checked" in say
