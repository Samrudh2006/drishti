"""Opening things: the name he says, and the thing that opens.

"Open X" is the request this user makes most often, and it arrives misspelled: speech
to text writes what it hears, so "chrome" comes back "crome", "youtube" "yutub",
"settings" "settigs", and half the sentence is Telugu. These tests prove the
resolution against a fixed list of real phrasings, the bound on the fuzzy matching
(a wrong launch is worse than a refusal), the settings pages, and the sentence a
person reads when nothing matches.

The launch itself is not here: `os.startfile` needs Windows, and the client's actor
is the thing that calls it.
"""

from __future__ import annotations

import json

import pytest

from drishti import instant, launcher, opening
from drishti.launcher import AppEntry
from drishti.server.session import Session
from tests.hosts import host_of

APPS = [
    AppEntry("Google Chrome", r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    AppEntry("Notepad", r"C:\Windows\notepad.exe"),
    AppEntry("Calculator", r"C:\Windows\calc.exe"),
    AppEntry("Spotify", r"C:\Users\sam\AppData\Roaming\Spotify\Spotify.exe"),
    AppEntry("File Explorer", r"C:\Windows\explorer.exe"),
    AppEntry(
        "Visual Studio Code",
        r"C:\Users\sam\AppData\Local\Programs\Microsoft VS Code\Code.exe",
        aliases=("code", "vscode"),
    ),
    AppEntry("Microsoft Teams", r"C:\Users\sam\AppData\Local\Microsoft\Teams\Teams.exe"),
]


@pytest.mark.parametrize(("phrase", "kind", "name"), opening.SPOKEN_OPEN_SET)
def test_every_real_phrasing_resolves_to_the_thing_he_meant(phrase: str, kind: str, name: str) -> None:
    opened = opening.resolve(phrase, apps=APPS)
    assert opened.ok, f"{phrase!r} -> {opened.said}"
    assert opened.target is not None
    assert opened.target.name == name, f"{phrase!r} -> {opened.target.name}"
    assert opened.target.kind == kind, f"{phrase!r} -> {opened.target.kind}"


def test_a_name_nothing_resembles_is_a_sentence_not_a_guess() -> None:
    opened = opening.resolve("open zzzqqq", apps=APPS)
    assert not opened.ok
    assert opened.target is None
    assert "zzzqqq" in opened.said


def test_the_refusal_is_in_the_language_he_spoke() -> None:
    assert opening.resolve("open zzzqqq", apps=APPS).said.startswith("I could not find")
    assert "దొరకలేదు" in opening.resolve("జ్జ్జ్ ఓపెన్ చెయ్", apps=APPS).said
    assert "नहीं मिली" in opening.resolve("ज़्ज़्ज़ खोलो", apps=APPS).said
    assert "dorakaledu" in opening.resolve("zzzqqq open chey", apps=APPS).said


def test_two_names_one_skeleton_ask_rather_than_pick() -> None:
    """Teams and Times are the same consonants: a guess here is a wrong window."""
    apps = [
        AppEntry("Microsoft Teams", r"C:\...\Teams.exe"),
        AppEntry("Times", r"C:\...\Times.exe"),
    ]
    opened = opening.resolve("open teams", apps=apps)
    assert not opened.ok
    assert "Teams" in opened.said and "Times" in opened.said


def test_a_name_that_is_not_close_stays_unmatched() -> None:
    """The fuzzy rule is bounded: "firefox" must not open Chrome because both browse."""
    opened = opening.resolve("open firefox", apps=[AppEntry("Google Chrome", r"C:\...\chrome.exe")])
    assert not opened.ok


def test_a_word_inside_a_longer_name_loses_to_the_short_one() -> None:
    """ "chrome" is Chrome, never Chrome Remote Desktop."""
    apps = [
        AppEntry("Chrome Remote Desktop", r"C:\...\remoting_host.exe"),
        AppEntry("Google Chrome", r"C:\...\chrome.exe"),
    ]
    opened = opening.resolve("open chrome", apps=apps)
    assert opened.ok and opened.target is not None
    assert "Remote" not in opened.target.name


def test_an_installed_app_beats_the_web_player_of_the_same_name() -> None:
    opened = opening.resolve("open spotify", apps=APPS)
    assert opened.ok and opened.target is not None
    assert opened.target.kind == "app"


def test_the_web_player_is_the_fallback_when_no_app_of_that_name_is_installed() -> None:
    """The table carries both, and the installed app wins the tie."""
    sites = [target for target in opening.SITES if target.name == "Spotify"]
    assert sites and host_of(sites[0].target) == "open.spotify.com"


def test_mail_is_gmail_even_when_a_mail_app_is_installed() -> None:
    apps = [AppEntry("Mail", r"C:\Program Files\WindowsApps\Mail.exe")]
    opened = opening.resolve("open mail", apps=apps)
    assert opened.ok and opened.target is not None
    assert opened.target.name == "Gmail"


def test_an_address_he_spelled_out_is_opened_as_an_address() -> None:
    opened = opening.resolve("open github.com", apps=APPS)
    assert opened.ok and opened.target is not None
    assert opened.target.target == "https://github.com"


def test_every_settings_page_is_a_settings_link_and_nothing_else() -> None:
    for target in opening.SETTINGS:
        assert target.target.startswith("ms-settings:")
        assert opening.is_uri(target.target)


def test_a_settings_page_can_be_opened_and_a_junk_one_cannot() -> None:
    from drishti.open_links import link_error

    assert link_error("ms-settings:bluetooth") is None
    assert link_error("ms-settings:network-wifi") is None
    assert link_error("ms-settings:") is None
    for bad in ("ms-settings:bluetooth extra", 'ms-settings:bluetooth"', "ms-settings:../x", "file:ms-settings:x"):
        assert link_error(bad) is not None, bad


def test_the_same_sentence_always_resolves_the_same_way() -> None:
    first = opening.resolve("yutub open chey", apps=APPS)
    second = opening.resolve("yutub open chey", apps=APPS)
    assert first == second


# -- the line the session writes --------------------------------------------


def test_the_open_line_carries_the_resolved_target() -> None:
    intent = instant.Intent("open", text="crome")
    lines = instant.plan(intent, 800, 600, opener=lambda name: r"C:\Program Files\Google\Chrome\chrome.exe")
    # Forward slashes: a Windows path in a quoted command line needs no escapes.
    assert lines == ['open "C:/Program Files/Google/Chrome/chrome.exe"']


def test_an_open_with_no_opener_still_goes_to_the_client_as_it_always_did() -> None:
    intent = instant.Intent("open", text="Notepad")
    assert instant.plan(intent, 800, 600) == ['open "Notepad"']


def test_a_refusal_reaches_the_person_as_the_sentence() -> None:
    def refuse(name: str) -> str:
        raise instant.InstantError(f"nothing called {name}")

    with pytest.raises(instant.InstantError, match="nothing called zzz"):
        instant.plan(instant.Intent("open", text="zzz"), 800, 600, opener=refuse)


def test_a_resolved_target_is_checked_like_any_other_address() -> None:
    """The resolver cannot smuggle a refused scheme past the link guard."""
    with pytest.raises(instant.InstantError):
        instant.plan(instant.Intent("open", text="notes"), 800, 600, opener=lambda _n: "file:///etc/passwd")


# -- the app list this machine has -----------------------------------------


def test_the_app_list_is_cached_to_disk_and_read_back(tmp_path, monkeypatch) -> None:
    calls: list[int] = []

    def scan() -> list[AppEntry]:
        calls.append(1)
        return [AppEntry("Notepad", r"C:\Windows\notepad.exe")]

    monkeypatch.setattr("drishti.launcher.scan", scan)
    # This test is about the round trip, so it arranges a walk that finished rather than
    # depending on the runner being fast enough to finish one. A hosted Windows runner
    # leaves a short report behind from an earlier scan, and a short walk is deliberately
    # not written to the day cache, so the file this test reads back never appeared.
    monkeypatch.setattr(
        "drishti.launcher.last_scan",
        lambda: launcher.ScanReport(seconds=0.4, entries=1),
    )
    monkeypatch.setattr(opening, "_cache", {"apps": None, "built_at": 0.0})

    first = opening.app_index(data_dir=tmp_path, now=1000.0)
    assert [entry.name for entry in first] == ["Notepad"]
    assert (tmp_path / "apps.json").is_file()

    # A fresh process reads the file instead of scanning again.
    monkeypatch.setattr(opening, "_cache", {"apps": None, "built_at": 0.0})
    second = opening.app_index(data_dir=tmp_path, now=1000.0 + 3600)
    assert [entry.name for entry in second] == ["Notepad"]
    assert len(calls) == 1

    # A day later the list is rebuilt.
    monkeypatch.setattr(opening, "_cache", {"apps": None, "built_at": 0.0})
    opening.app_index(data_dir=tmp_path, now=1000.0 + opening.APP_CACHE_SECONDS + 1)
    assert len(calls) == 2


def test_a_corrupt_cache_is_rescanned_rather_than_crashing(tmp_path, monkeypatch) -> None:
    (tmp_path / "apps.json").write_text(json.dumps({"entries": "not a list"}), encoding="utf-8")
    monkeypatch.setattr(opening, "_cache", {"apps": None, "built_at": 0.0})
    monkeypatch.setattr("drishti.launcher.scan", lambda: [AppEntry("Notepad", r"C:\Windows\notepad.exe")])
    assert [entry.name for entry in opening.app_index(data_dir=tmp_path, now=5.0)] == ["Notepad"]


def test_the_language_of_the_sentence_follows_the_sentence() -> None:
    assert opening.language_of("open chrome") == "en"
    assert opening.language_of("chrome open chey") == "tenglish"
    assert opening.language_of("క్రోమ్ ఓపెన్ చెయ్") == "te"
    assert opening.language_of("क्रोम खोलो") == "hi"


# -- the session's half of it ----------------------------------------------


class Bare(Session):
    """A session with only the fields the opener needs.

    `_deep_done` is one of them since the deep walk became a miss's business: the refusal
    for a name the quick list misses starts the walk, so a stub without the flag cannot
    reach the sentence this file is about.
    """

    def __init__(self, apps: list[AppEntry], said: str = "") -> None:
        self._apps = apps
        self.open_said = said
        self._deep_done = True


def test_the_session_turns_a_misheard_name_into_the_program() -> None:
    stub = Bare([AppEntry("Notepad", r"C:\Windows\notepad.exe")])
    # The installed entry carries the path and the built-in carries the bare name;
    # either is the right program, so the assertion is about the program.
    assert stub.open_target("notpad").lower().endswith("notepad.exe")
    assert stub.open_said == "Opening Notepad."


def test_the_session_refuses_in_the_sentence_the_person_reads() -> None:
    stub = Bare([AppEntry("Notepad", r"C:\Windows\notepad.exe")])
    with pytest.raises(instant.InstantError) as caught:
        stub.open_target("zzzqqq")
    assert "zzzqqq" in str(caught.value)
    assert stub.open_said == str(caught.value)
