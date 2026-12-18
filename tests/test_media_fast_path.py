"""The media fast path: what serves each command, what it costs, and what it says.

The media keys, the session reader and the shell are injected everywhere here, so
these tests prove the routing, the deep links, the confirmation and the sentences
without a Windows box, a speaker or a browser. The two things they cannot prove are
the syscalls (`SendInput`, `os.startfile`) and whether a player really starts on a
given machine; both are labelled unexecuted, and `drishti media --selftest --keys`
is the check that runs them on his laptop.
"""

from __future__ import annotations

import json

import pytest

from drishti.media import (
    OPENED_SEARCH,
    OPENED_WATCH,
    SPOKEN_SET,
    KEYS_MS,
    MediaCommand,
    MediaRouter,
    NowPlaying,
    RecordingLauncher,
    RecordingTransport,
    ScriptedSession,
    StaticSession,
    first_video,
    lane,
    parse,
    route_for,
    spotify_uri,
)

KESARIYA = NowPlaying("Kesariya", "Arijit Singh", "Spotify", playing=True)
NOTHING_ON = NowPlaying()


class Youtube:
    """A resolver that answers with a fixed video, or with nothing."""

    def __init__(self, video: str = "BddP6PYo2gs", title: str = "Kesariya") -> None:
        self.video = video
        self.title = title
        self.asked: list[str] = []

    def resolve(self, query: str):
        self.asked.append(query)
        if not self.video:
            return None
        from drishti.media import Resolved

        return Resolved(f"https://www.youtube.com/watch?v={self.video}", self.title)


class Focus:
    def __init__(self, app: str = "") -> None:
        self.name = app

    def app(self) -> str:
        return self.name


def build(
    states: list[NowPlaying] | None = None,
    *,
    resolver=None,
    foreground: str = "",
    confirm_key: bool = True,
    state: NowPlaying | None = None,
) -> tuple[MediaRouter, RecordingTransport, RecordingLauncher, list[int]]:
    transport = RecordingTransport()
    launcher = RecordingLauncher()
    waits: list[int] = []
    session = ScriptedSession(states) if states is not None else StaticSession(state or KESARIYA)
    router = MediaRouter(
        transport,
        session,
        launcher=launcher,
        resolver=resolver,
        foreground=Focus(foreground),
        confirm_key=confirm_key,
        settle=waits.append,
    )
    return router, transport, launcher, waits


# -- the fixed set ----------------------------------------------------------


@pytest.mark.parametrize(("text", "action", "app", "query"), SPOKEN_SET)
def test_every_row_of_the_fixed_set_is_understood(text: str, action: str, app: str, query: str) -> None:
    command = parse(text)
    assert command is not None, text
    assert (command.action, command.app, command.query) == (action, app, query)


@pytest.mark.parametrize(("text", "action", "app", "query"), SPOKEN_SET)
def test_every_row_of_the_fixed_set_has_a_fast_path(text: str, action: str, app: str, query: str) -> None:
    """No row of the fixed set may fall back to a plan: this is the daily use."""
    command = parse(text)
    assert command is not None
    route = route_for(command)
    assert route.fast, f"{text!r} would go to the planner"


# -- what serves what, and what it costs ------------------------------------


def test_a_transport_action_is_one_key_and_nothing_else() -> None:
    route = route_for(parse("volume up"))
    assert route.path == "keys"
    assert route.cost_ms == KEYS_MS
    assert route.ceiling_ms == KEYS_MS


def test_play_and_pause_pay_for_a_read_because_the_key_toggles() -> None:
    route = route_for(parse("pause chey"))
    assert route.path == "keys"
    assert route.cost_ms > KEYS_MS


def test_a_youtube_song_resolves_to_a_watch_url() -> None:
    assert route_for(parse("youtube lo kesariya play chey")).path == "resolved"


def test_youtube_without_a_resolver_opens_a_search_and_says_so() -> None:
    route = route_for(parse("play kesariya on youtube"), can_resolve=False)
    assert route.path == "search"
    assert "click" in route.detail


def test_youtube_music_has_no_resolver_so_it_is_a_search() -> None:
    assert route_for(parse("youtube music lo lofi beats play chey")).path == "search"


def test_spotify_uses_its_own_search_deep_link() -> None:
    assert route_for(parse("spotify lo kesariya play chey")).path == "spotify"


def test_a_player_with_no_fast_path_is_left_to_the_planner() -> None:
    route = route_for(parse("vlc lo tum hi ho play chey"))
    assert route.path == "planner"
    assert not route.fast


def test_a_named_song_costs_more_than_a_key_and_less_than_a_plan() -> None:
    song = route_for(parse("play kesariya on youtube"))
    key = route_for(parse("next song"))
    assert key.cost_ms < song.cost_ms < song.ceiling_ms


# -- the lane the session asks ----------------------------------------------


def test_the_lane_takes_a_media_command_and_leaves_the_rest_alone() -> None:
    assert lane("pause chey") is not None
    assert lane("youtube lo kesariya play chey") is not None
    assert lane("open spotify") is None
    assert lane("scroll down") is None
    assert lane("what is the time") is None


def test_the_lane_refuses_a_player_it_has_no_fast_path_for() -> None:
    """A player we cannot drive quickly goes to the planner, as it always did."""
    assert lane("vlc lo tum hi ho play chey") is None


# -- a named song on YouTube ------------------------------------------------


def test_a_named_song_opens_the_top_video_and_confirms_it() -> None:
    # Nothing playing, then the video the browser started.
    router, transport, launcher, _ = build(
        [NOTHING_ON, NOTHING_ON, NowPlaying("Kesariya - Brahmastra", "", "Chrome", playing=True)],
        resolver=Youtube(),
    )
    result = router.run(parse("youtube lo kesariya play chey"))
    assert launcher.opened == ["https://www.youtube.com/watch?v=BddP6PYo2gs"]
    assert result.ok and result.path == "resolved"
    assert "Kesariya" in result.said
    assert transport.pressed == []


def test_a_song_it_cannot_confirm_is_reported_as_the_video_it_opened() -> None:
    router, _, launcher, _ = build([NOTHING_ON] * 8, resolver=Youtube())
    result = router.run(parse("youtube lo kesariya play chey"))
    assert not result.ok
    assert launcher.opened and "watch?v=" in launcher.opened[0]
    assert result.said == OPENED_WATCH["tenglish"].format(title="Kesariya")


def test_without_a_resolver_it_opens_the_search_and_never_claims_the_song() -> None:
    router, _, launcher, _ = build([NOTHING_ON] * 8, resolver=None)
    result = router.run(parse("play kesariya on youtube"))
    assert launcher.opened == ["https://www.youtube.com/results?search_query=kesariya"]
    assert not result.ok
    assert result.said == OPENED_SEARCH["en"].format(app="YouTube", query="kesariya")


def test_a_resolver_that_finds_nothing_falls_back_to_the_search_page() -> None:
    router, _, launcher, _ = build([NOTHING_ON] * 8, resolver=Youtube(video=""))
    router.run(parse("play kesariya on youtube"))
    assert launcher.opened == ["https://www.youtube.com/results?search_query=kesariya"]


def test_a_song_already_playing_is_not_restarted() -> None:
    router, transport, launcher, _ = build(state=KESARIYA, resolver=Youtube())
    result = router.run(parse("spotify lo kesariya play chey"))
    assert result.ok and result.path == "already"
    assert launcher.opened == [] and transport.pressed == []


def test_a_paused_song_is_resumed_rather_than_restarted() -> None:
    paused = NowPlaying("Kesariya", "Arijit Singh", "Spotify", playing=False)
    router, transport, launcher, _ = build(state=paused, resolver=Youtube())
    result = router.run(parse("spotify lo kesariya play chey"))
    assert result.ok
    assert transport.pressed == [("play", 1)]
    assert launcher.opened == []


# -- Spotify ----------------------------------------------------------------


def test_spotify_opens_its_own_search_and_presses_its_confirm_key_when_it_has_focus() -> None:
    router, transport, launcher, waits = build(
        [NOTHING_ON, NOTHING_ON, NowPlaying("Kesariya", "Arijit Singh", "Spotify", playing=True)],
        foreground="Spotify",
    )
    result = router.run(parse("spotify lo kesariya play chey"))
    assert launcher.opened == ["spotify:search:kesariya"]
    assert transport.keys == [0x0D]
    assert result.ok


def test_spotify_never_presses_a_key_when_it_does_not_have_the_focus() -> None:
    """A stray Enter lands in whatever does have it, so the check comes first."""
    router, transport, launcher, _ = build([NOTHING_ON] * 8, foreground="Code")
    result = router.run(parse("spotify lo kesariya play chey"))
    assert launcher.opened == ["spotify:search:kesariya"]
    assert transport.keys == []
    assert not result.ok
    assert result.said == OPENED_SEARCH["tenglish"].format(app="Spotify", query="kesariya")


def test_spotify_links_a_playlist_id_rather_than_searching_for_it() -> None:
    assert spotify_uri("spotify:playlist:37i9dQZF1DXcBWIGoYBM5M") == "spotify:playlist:37i9dQZF1DXcBWIGoYBM5M"
    assert (
        spotify_uri("https://open.spotify.com/track:4cOdK2wGLETKBW3PvgPWqT") == "spotify:track:4cOdK2wGLETKBW3PvgPWqT"
    )
    assert spotify_uri("arijit singh", "playlist") == "spotify:search:arijit+singh"


def test_a_playlist_word_is_a_kind_and_not_part_of_the_search() -> None:
    command = parse("spotify lo arijit singh playlist play chey")
    assert command is not None
    assert command.kind == "playlist"
    assert command.query == "arijit singh"


# -- what it says when it cannot -------------------------------------------


def test_a_player_with_no_fast_path_is_refused_in_one_sentence() -> None:
    router, transport, launcher, _ = build()
    result = router.run(MediaCommand("play_track", app="VLC", query="tum hi ho"))
    assert not result.ok and result.path == "refused"
    assert launcher.opened == [] and transport.pressed == []


def test_a_launcher_that_fails_is_a_sentence_rather_than_a_claim() -> None:
    class Broken(RecordingLauncher):
        def open_uri(self, uri: str) -> None:
            raise OSError("no handler")

    router = MediaRouter(
        RecordingTransport(),
        StaticSession(NOTHING_ON),
        launcher=Broken(),
        resolver=Youtube(),
        settle=lambda _ms: None,
    )
    result = router.run(parse("play kesariya on youtube"))
    assert not result.ok and result.path == "failed"
    assert "YouTube" in result.said


def test_the_sentences_exist_in_all_four_languages() -> None:
    for table in (OPENED_SEARCH, OPENED_WATCH):
        assert set(table) == {"en", "tenglish", "te", "hi"}


# -- reading YouTube's own page --------------------------------------------


def test_the_first_video_on_a_search_page_is_the_top_result() -> None:
    page = (
        '{"contents":{"videoRenderer":{"videoId":"BddP6PYo2gs","title":{"runs":[{"text":"Kesariya - Brahmastra"}]}}}}'
    )
    found = first_video(page)
    assert found is not None
    assert found.url == "https://www.youtube.com/watch?v=BddP6PYo2gs"
    assert found.title == "Kesariya - Brahmastra"


def test_a_consent_page_resolves_to_nothing_rather_than_a_guess() -> None:
    assert first_video("<html><body>Before you continue to YouTube</body></html>") is None
    assert first_video("") is None


def test_a_title_with_quotes_in_it_is_unescaped_not_broken() -> None:
    """A quote inside a title is escaped in YouTube's own JSON: read it, do not stop at it."""
    payload = {
        "contents": {
            "videoRenderer": {
                "videoId": "Umqb9KENgmk",
                "title": {"runs": [{"text": '"Tum Hi Ho" Aashiqui 2'}]},
            }
        }
    }
    found = first_video(json.dumps(payload))
    assert found is not None and found.title == '"Tum Hi Ho" Aashiqui 2'


# -- what the router reports ------------------------------------------------


def test_every_result_carries_its_path_and_its_cost() -> None:
    router, _, _, _ = build(state=KESARIYA)
    result = router.run(parse("pause chey"))
    assert result.path == "keys"
    assert result.ms >= 0


def test_a_read_is_a_read_not_a_press() -> None:
    router, transport, launcher, _ = build(state=KESARIYA)
    result = router.run(parse("what is playing"))
    assert result.ok and result.path == "read"
    assert transport.pressed == [] and launcher.opened == []


def test_the_session_asks_the_media_lane_before_it_plans() -> None:
    """The lane is what keeps a media command off the planner's path."""
    from drishti.server.session import Session

    class Bare(Session):
        def __init__(self) -> None:
            pass

    stub = Bare()
    assert stub.media_command("pause chey") is not None
    assert stub.media_command("open spotify") is None
    assert stub.media_command("scroll down") is None
