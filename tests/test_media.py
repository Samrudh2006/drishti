"""Media: what is playing, the keys that change it, and honest confirmation.

The transport and the session reader are injected everywhere here, so these tests
prove the routing, the press arithmetic and the confirmation logic without a
Windows box, a speaker or a music app. The one thing that cannot be proven here is
the Windows syscall itself, and that is labelled unexecuted in the README.
"""

from __future__ import annotations

import json
import subprocess
from typing import Any

import pytest

from drishti.media import (
    NOTHING,
    VK_MEDIA_NEXT_TRACK,
    VK_MEDIA_PLAY_PAUSE,
    VK_MEDIA_PREV_TRACK,
    VK_VOLUME_MUTE,
    VK_VOLUME_UP,
    MediaCommand,
    MediaRouter,
    NowPlaying,
    RecordingTransport,
    ScriptedSession,
    StaticSession,
    WindowsSession,
    WindowsTransport,
    _app_name,
    key_code,
    parse,
    parse_smtc,
    press_count,
    router_for,
)

KESARIYA = NowPlaying("Kesariya", "Arijit Singh", "Spotify", playing=True)
OTHER = NowPlaying("Tum Hi Ho", "Arijit Singh", "Spotify", playing=True)


def router(
    states: list[NowPlaying] | None = None,
    *,
    opened: list[str] | None = None,
    searched: list[tuple[str, str]] | None = None,
) -> tuple[MediaRouter, RecordingTransport, ScriptedSession, list[int]]:
    transport = RecordingTransport()
    session = ScriptedSession(states or [KESARIYA])
    waits: list[int] = []
    opened = opened if opened is not None else []
    searched = searched if searched is not None else []
    built = MediaRouter(
        transport,
        session,
        open_app=lambda app: opened.append(app) or True,
        search_track=lambda app, query: searched.append((app, query)) or True,
        settle=waits.append,
    )
    return built, transport, session, waits


# -- understanding the instruction ------------------------------------------


@pytest.mark.parametrize(
    ("text", "action"),
    [
        ("pause", "pause"),
        ("pause chey", "pause"),
        ("pause the music", "pause"),
        ("play the next song", "next"),
        ("next paata", "next"),
        ("skip this song", "next"),
        ("previous song", "previous"),
        ("mundu paata", "previous"),
        ("volume up", "volume_up"),
        ("volume penchu", "volume_up"),
        ("శబ్దం పెంచు", "volume_up"),
        ("आवाज़ बढ़ाओ", "volume_up"),
        ("volume down", "volume_down"),
        ("sound taggu", "volume_down"),
        ("mute", "mute"),
        ("mute chey", "mute"),
        ("మ్యూట్", "mute"),
        ("म्यूट करो", "mute"),
        ("stop the music", "stop"),
        ("పాట ఆపు", "stop"),
        ("గానా ఆపు", "stop"),
    ],
)
def test_a_media_instruction_is_understood_in_every_language(text: str, action: str) -> None:
    command = parse(text)
    assert command is not None, text
    assert command.action == action


@pytest.mark.parametrize(
    ("text", "app", "query"),
    [
        ("spotify lo kesariya play chey", "Spotify", "kesariya"),
        ("play kesariya on spotify", "Spotify", "kesariya"),
        ("youtube lo lofi beats play chey", "YouTube", "lofi beats"),
        ("vlc lo tum hi ho play chey", "VLC", "tum hi ho"),
    ],
)
def test_a_named_app_and_track_become_one_command(text: str, app: str, query: str) -> None:
    command = parse(text)
    assert command is not None
    assert command.action == "play_track"
    assert command.app == app
    assert command.query == query


@pytest.mark.parametrize(
    "text",
    ["open spotify", "play a game", "playlist add", "stop", "play", "next", "why is this playing"],
)
def test_something_that_is_not_a_media_command_is_left_alone(text: str) -> None:
    """The parser must not swallow the launcher's job or an ambiguous word.

    A bare "stop" means stop the agent. "Open Spotify" belongs to the launcher.
    "Play a game" is not music. Getting this wrong is how a music verb hijacks an
    unrelated instruction.
    """
    assert parse(text) is None


def test_the_language_is_carried_so_the_reply_can_match_it() -> None:
    assert parse("pause chey").language == "tenglish"
    assert parse("పాట ఆపు").language == "te"
    assert parse("म्यूट करो").language == "hi"
    assert parse("pause").language == "en"


def test_asking_what_is_playing_is_a_read_not_a_press() -> None:
    command = parse("what is playing")
    assert command is not None and command.action == "now"
    built, transport, _, _ = router([KESARIYA])
    result = built.run(command)
    assert transport.pressed == []
    assert result.said == "Playing: Kesariya - Arijit Singh (Spotify)"


# -- the keys ---------------------------------------------------------------


def test_each_action_maps_to_one_virtual_key() -> None:
    assert key_code("play") == VK_MEDIA_PLAY_PAUSE
    assert key_code("pause") == VK_MEDIA_PLAY_PAUSE
    assert key_code("next") == VK_MEDIA_NEXT_TRACK
    assert key_code("previous") == VK_MEDIA_PREV_TRACK
    assert key_code("volume_up") == VK_VOLUME_UP
    assert key_code("mute") == VK_VOLUME_MUTE


def test_an_unknown_action_is_refused_rather_than_guessed() -> None:
    with pytest.raises(ValueError):
        key_code("rewind")


def test_play_while_playing_presses_nothing() -> None:
    """The media key toggles. Pressing it while playing would pause the song."""
    assert press_count("play", KESARIYA) == 0
    assert press_count("pause", KESARIYA) == 1


def test_pause_while_paused_presses_nothing() -> None:
    paused = NowPlaying("Kesariya", "Arijit Singh", "Spotify", playing=False)
    assert press_count("pause", paused) == 0
    assert press_count("play", paused) == 1


def test_volume_and_track_keys_always_press_once() -> None:
    for action in ("next", "previous", "stop", "volume_up", "volume_down", "mute"):
        assert press_count(action, KESARIYA) == 1


# -- running a command ------------------------------------------------------


def test_play_while_playing_does_not_touch_the_transport() -> None:
    built, transport, _, _ = router([KESARIYA])
    result = built.run(MediaCommand("play"))
    assert transport.pressed == []
    assert result.ok
    assert result.said == "Playing: Kesariya - Arijit Singh (Spotify)"


def test_pausing_reports_the_state_after_the_press_not_before() -> None:
    paused = NowPlaying("Kesariya", "Arijit Singh", "Spotify", playing=False)
    built, transport, _, _ = router([KESARIYA, paused])
    result = built.run(MediaCommand("pause"))
    assert transport.pressed == [("pause", 1)]
    assert result.said == "Paused: Kesariya - Arijit Singh (Spotify)"


def test_next_reports_whatever_the_player_actually_moved_to() -> None:
    built, transport, _, _ = router([KESARIYA, OTHER])
    result = built.run(MediaCommand("next"))
    assert transport.pressed == [("next", 1)]
    assert result.said == "Playing: Tum Hi Ho - Arijit Singh (Spotify)"


def test_pausing_with_nothing_playing_says_so_and_presses_nothing() -> None:
    built, transport, _, _ = router([NowPlaying()])
    result = built.run(MediaCommand("pause"))
    assert transport.pressed == []
    assert not result.ok
    assert result.said == NOTHING["en"]


def test_the_refusal_is_in_the_users_language() -> None:
    built, _, _, _ = router([NowPlaying()])
    result = built.run(MediaCommand("pause", language="te"))
    assert result.said == NOTHING["te"]


# -- playing a named track --------------------------------------------------


def test_a_track_that_is_already_playing_is_not_restarted() -> None:
    built, transport, _, _ = router([KESARIYA])
    result = built.run(MediaCommand("play_track", app="Spotify", query="kesariya"))
    assert transport.pressed == []
    assert result.ok
    assert "Kesariya" in result.said


def test_a_paused_track_is_resumed_instead_of_restarted() -> None:
    paused = NowPlaying("Kesariya", "Arijit Singh", "Spotify", playing=False)
    playing = NowPlaying("Kesariya", "Arijit Singh", "Spotify", playing=True)
    built, transport, _, waits = router([paused, playing])
    result = built.run(MediaCommand("play_track", app="Spotify", query="kesariya"))
    assert transport.pressed == [("play", 1)]
    assert result.ok
    assert waits, "it waited for the player before asking again"


def test_a_named_track_opens_the_app_then_searches_then_confirms() -> None:
    opened: list[str] = []
    searched: list[tuple[str, str]] = []
    built, transport, _, _ = router([OTHER, KESARIYA], opened=opened, searched=searched)
    result = built.run(MediaCommand("play_track", app="Spotify", query="kesariya"))
    assert opened == ["Spotify"]
    assert searched == [("Spotify", "kesariya")]
    assert result.ok
    assert result.said == "Playing: Kesariya - Arijit Singh (Spotify)"


def test_a_track_that_cannot_be_confirmed_reports_what_is_actually_playing() -> None:
    """Never fake a match. This is the whole rule."""
    built, _, _, _ = router([OTHER, OTHER])
    result = built.run(MediaCommand("play_track", app="Spotify", query="kesariya"))
    assert not result.ok
    assert "Tum Hi Ho" in result.said
    assert "Playing: Kesariya" not in result.said


def test_the_unconfirmed_message_is_in_the_users_language() -> None:
    built, _, _, _ = router([OTHER, OTHER])
    result = built.run(MediaCommand("play_track", app="Spotify", query="kesariya", language="tenglish"))
    assert "confirm cheyyaleka" in result.said
    assert "Tum Hi Ho" in result.said


def test_a_track_found_paused_is_started_after_the_search() -> None:
    paused = NowPlaying("Kesariya", "Arijit Singh", "Spotify", playing=False)
    playing = NowPlaying("Kesariya", "Arijit Singh", "Spotify", playing=True)
    built, transport, _, _ = router([OTHER, paused, playing])
    result = built.run(MediaCommand("play_track", app="Spotify", query="kesariya"))
    assert transport.pressed == [("play", 1)]
    assert result.ok and result.said.startswith("Playing")


# -- what is playing --------------------------------------------------------


@pytest.mark.parametrize(
    ("state", "line"),
    [
        (NowPlaying(), "Nothing playing"),
        # A snapshot that does not say it is playing is reported as paused: the
        # line never claims playback we have not been told about.
        (NowPlaying("Kesariya"), "Paused: Kesariya"),
        (NowPlaying("Kesariya", "Arijit Singh"), "Paused: Kesariya - Arijit Singh"),
        (NowPlaying("Kesariya", "Arijit Singh", "Spotify"), "Paused: Kesariya - Arijit Singh (Spotify)"),
        (NowPlaying("Kesariya", "Arijit Singh", "Spotify", playing=True), "Playing: Kesariya - Arijit Singh (Spotify)"),
        (NowPlaying("Kesariya", "", "Spotify", playing=False), "Paused: Kesariya (Spotify)"),
    ],
)
def test_the_pill_line_never_invents_a_track(state: NowPlaying, line: str) -> None:
    assert state.line() == line


@pytest.mark.parametrize(
    ("query", "title", "artist", "expected"),
    [
        ("kesariya", "Kesariya", "Arijit Singh", True),
        ("KESARIYA", "kesariya", "", True),
        ("kesariya", "Kesariya (From Brahmastra)", "Arijit Singh", True),
        ("arijit", "Kesariya", "Arijit Singh", True),
        ("tum hi ho", "Kesariya", "Arijit Singh", False),
        ("lofi beats", "Kesariya", "Arijit Singh", False),
        ("", "Kesariya", "Arijit Singh", False),
    ],
)
def test_matching_a_track_is_loose_but_not_wrong(
    query: str, title: str, artist: str, expected: bool
) -> None:
    assert NowPlaying(title, artist).matches(query) is expected


# -- the Windows reader, parsed without Windows -----------------------------


def test_smtc_json_becomes_a_snapshot() -> None:
    raw = json.dumps(
        {
            "title": "Kesariya",
            "artist": "Arijit Singh",
            "app": "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify",
            "playing": True,
        }
    )
    state = parse_smtc(raw)
    assert state == NowPlaying("Kesariya", "Arijit Singh", "Spotify", True)


def test_smtc_with_no_session_is_nothing_playing() -> None:
    assert parse_smtc('{"title":"","artist":"","app":"","playing":false}').idle


@pytest.mark.parametrize("raw", ["", "   ", "not json", "[]", "null"])
def test_a_broken_smtc_reply_is_nothing_playing_not_a_crash(raw: str) -> None:
    assert parse_smtc(raw).idle


def test_an_app_id_becomes_a_readable_app_name() -> None:
    assert _app_name("SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify") == "Spotify"
    assert _app_name("Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic") == "Microsoft.ZuneMusic"
    assert _app_name("") == ""


def test_the_windows_reader_returns_nothing_when_powershell_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        raise OSError("no powershell")

    monkeypatch.setattr(subprocess, "run", boom)
    assert WindowsSession().now_playing().idle


def test_the_windows_transport_refuses_off_windows_instead_of_pretending() -> None:
    if __import__("sys").platform == "win32":  # pragma: no cover - not this box
        pytest.skip("this is the platform it is for")
    with pytest.raises(OSError):
        WindowsTransport().press("pause")


def test_the_router_can_be_built_with_injected_parts() -> None:
    built = router_for(RecordingTransport(), StaticSession(KESARIYA))
    assert built.run(MediaCommand("now")).said.startswith("Playing: Kesariya")


# -- the eval set -----------------------------------------------------------


def test_every_media_instruction_in_the_eval_set_is_understood() -> None:
    """The eval set is the promise to the user: these sentences, in his speech."""
    with open("evals/tenglish_questions.json", encoding="utf-8") as handle:
        cases = json.load(handle)["media"]
    assert len(cases) >= 20
    for case in cases:
        command = parse(case["text"])
        assert command is not None, case["text"]
        assert command.action == case["action"], case["text"]
        if "app" in case:
            assert command.app == case["app"], case["text"]
        if "query" in case:
            assert command.query == case["query"], case["text"]


# -- where it sits in the pipeline ------------------------------------------


def test_playback_is_its_own_route_not_a_browser_trip() -> None:
    from drishti.deliver import route

    assert route("pause chey") == "media"
    assert route("volume up") == "media"
    assert route("play kesariya on spotify") == "media"
    assert route("open chrome") == "screen"
    assert route("make a deck about tea") == "artifact"


def test_the_pill_shows_what_is_playing_while_it_waits() -> None:
    from drishti.pill.model import PillModel

    pill = PillModel()
    assert pill.detail() == ""
    pill.set_now_playing(KESARIYA.line())
    assert pill.detail() == "Playing: Kesariya - Arijit Singh (Spotify)"
    pill.heard("pause chey")
    assert pill.detail().startswith("Playing:")
    pill.listening()
    assert pill.detail() == ""
    pill.set_now_playing("")
    assert pill.detail() == ""


def test_the_cli_parses_and_presses_nothing_unless_asked(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from drishti.cli import main

    assert main(["media", "pause chey"]) == 0
    said = capsys.readouterr().out
    assert "would press pause 1 time" in said
    assert "pass --keys" in said

    assert main(["media", "spotify lo kesariya play chey"]) == 0
    assert "Spotify" in capsys.readouterr().out

    assert main(["media", "make a deck"]) == 2
    assert "not a media instruction" in capsys.readouterr().out


def test_the_windows_reader_runs_one_fixed_script_and_takes_no_input(monkeypatch: pytest.MonkeyPatch) -> None:
    """The PowerShell script is a constant, not a template.

    Nothing a model writes can reach it: the reader takes no argument, the script is
    the module's own constant, and the vector is a list. If a future change starts
    interpolating a track name, an app name or a window title into the script, this
    fails, because the vector is compared exactly.
    """
    from types import SimpleNamespace

    import drishti.media as media

    seen: list[tuple[Any, dict[str, Any]]] = []

    def run(argv: Any, **kwargs: Any) -> Any:
        seen.append((argv, kwargs))
        return SimpleNamespace(stdout="", returncode=0)

    monkeypatch.setattr(media.subprocess, "run", run)
    assert not media.WindowsSession().now_playing().playing
    [(argv, kwargs)] = seen
    assert argv == ["powershell", "-NoProfile", "-NonInteractive", "-Command", media._SMTC_SCRIPT]
    assert kwargs.get("shell") in (None, False)
