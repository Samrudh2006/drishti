"""The daily case: the things he does with his voice every day, end to end.

Music is the one job he said he would use every day ("controlling YouTube and music
apps like Spotify by voice"), so this file tests the eight requests a stranger would
try on the first day - play a song by name, pause, resume, skip, go back, volume,
"play something Telugu", switch players, stop - in the four ways he says them, and
then the cases where a wrong answer is worse than a refusal: a play with nothing
playing, a stop the player ignores, and a second player starting while the first is
still playing.

Every part is injected: the transport and the shell are one timeline so the *order*
of a pause and an open can be asserted, and the session is scripted. What this file
cannot prove is the syscalls (SendInput, os.startfile) and what a real player does;
those are labelled unexecuted in docs/MEDIA.md and `drishti media --selftest --keys`
is the check that runs them on his laptop.
"""

from __future__ import annotations

import pytest

from drishti.media import (
    NOTHING_TO_RESUME,
    OPENED_SEARCH,
    OPENED_WATCH,
    PLAYER_NOT_PLAYING,
    STILL_PLAYING,
    VOLUME_STEP,
    VOLUME_STEP_LITTLE,
    MediaCommand,
    MediaRouter,
    NowPlaying,
    Resolved,
    ScriptedSession,
    StaticSession,
    lane,
    parse,
    presses_for,
    route_for,
)

KESARIYA = NowPlaying("Kesariya", "Arijit Singh", "Spotify", playing=True)
PAUSED = NowPlaying("Kesariya", "Arijit Singh", "Spotify", playing=False)
OTHER = NowPlaying("Tum Hi Ho", "Arijit Singh", "Spotify", playing=True)
YOUTUBE_TAB = NowPlaying("Tum Hi Ho", "", "Chrome", playing=True)
NOTHING = NowPlaying()


class Timeline:
    """The transport and the shell in one list, so the order of a pause and an open
    can be asserted. A pause that lands after the open pauses the wrong player."""

    def __init__(self) -> None:
        self.events: list[tuple[object, ...]] = []

    def press(self, action: str, count: int = 1) -> None:
        self.events.append(("press", action, count))

    def press_key(self, code: int) -> None:
        self.events.append(("key", code))

    def open_uri(self, uri: str) -> None:
        self.events.append(("open", uri))


class Youtube:
    """A resolver with a fixed top result, which records what it was asked."""

    def __init__(self, video: str = "BddP6PYo2gs", title: str = "Kesariya") -> None:
        self.video = video
        self.title = title
        self.asked: list[str] = []

    def resolve(self, query: str) -> Resolved | None:
        self.asked.append(query)
        if not self.video:
            return None
        return Resolved(f"https://www.youtube.com/watch?v={self.video}", self.title)


class Focus:
    def __init__(self, app: str = "") -> None:
        self.name = app

    def app(self) -> str:
        return self.name


def build(
    states: list[NowPlaying] | None = None,
    *,
    state: NowPlaying | None = None,
    resolver: object = None,
    foreground: str = "",
) -> tuple[MediaRouter, Timeline]:
    timeline = Timeline()
    session = ScriptedSession(states) if states is not None else StaticSession(state or KESARIYA)
    router = MediaRouter(
        timeline,
        session,
        launcher=timeline,
        resolver=resolver,
        foreground=Focus(foreground),
        settle=lambda _ms: None,
    )
    return router, timeline


def presses(timeline: Timeline) -> list[tuple[object, ...]]:
    return [event for event in timeline.events if event[0] == "press"]


# -- the eight requests, in the four ways he says them ----------------------


@pytest.mark.parametrize("text", ["pause", "pause chey", "aagipo", "पॉज़ करो"])
def test_pause_presses_the_one_key_and_reports_the_state_after(text: str) -> None:
    router, timeline = build([KESARIYA, PAUSED])
    result = router.run(parse(text))
    assert presses(timeline) == [("press", "pause", 1)]
    assert result.ok and result.said.startswith("Paused")


@pytest.mark.parametrize("text", ["resume chey", "play chey", "चलाओ", "వాయించు"])
def test_resume_starts_a_paused_track(text: str) -> None:
    router, timeline = build([PAUSED, KESARIYA])
    result = router.run(parse(text))
    assert presses(timeline) == [("press", "play", 1)]
    assert result.ok and result.said.startswith("Playing")


@pytest.mark.parametrize("text", ["next song", "next paata", "తదుపరి పాట", "अगला गाना"])
def test_skip_moves_to_the_next_track(text: str) -> None:
    router, timeline = build([KESARIYA, OTHER])
    result = router.run(parse(text))
    assert presses(timeline) == [("press", "next", 1)]
    assert "Tum Hi Ho" in result.said


@pytest.mark.parametrize("text", ["previous song", "mundu paata", "మునుపటి పాట", "पिछला गाना"])
def test_going_back_moves_to_the_previous_track(text: str) -> None:
    router, timeline = build([OTHER, KESARIYA])
    result = router.run(parse(text))
    assert presses(timeline) == [("press", "previous", 1)]
    assert "Kesariya" in result.said


@pytest.mark.parametrize("text", ["volume up", "volume penchu", "శబ్దం పెంచు", "आवाज़ बढ़ाओ"])
def test_volume_up_is_a_step_of_presses(text: str) -> None:
    router, timeline = build(state=KESARIYA)
    result = router.run(parse(text))
    assert presses(timeline) == [("press", "volume_up", VOLUME_STEP)]
    assert result.ok


@pytest.mark.parametrize("text", ["volume down", "sound taggu", "శబ్దం తగ్గించు", "आवाज़ कम करो"])
def test_volume_down_is_a_step_of_presses(text: str) -> None:
    router, timeline = build(state=KESARIYA)
    result = router.run(parse(text))
    assert presses(timeline) == [("press", "volume_down", VOLUME_STEP)]
    assert result.ok


@pytest.mark.parametrize("text", ["stop the music", "paata aapu", "పాట ఆపు", "गाना बंद"])
def test_stop_stops_it(text: str) -> None:
    router, timeline = build([KESARIYA, NOTHING])
    result = router.run(parse(text))
    assert presses(timeline) == [("press", "stop", 1)]
    assert result.ok and result.said == "Nothing playing"


@pytest.mark.parametrize("text", ["what is playing", "emi paata vastundi", "ఏమి పాట", "क्या चल रहा"])
def test_asking_what_is_playing_reads_and_presses_nothing(text: str) -> None:
    router, timeline = build(state=KESARIYA)
    result = router.run(parse(text))
    assert timeline.events == []
    assert result.said == "Playing: Kesariya - Arijit Singh (Spotify)"


@pytest.mark.parametrize(
    "text",
    [
        "play kesariya on youtube",
        "youtube lo kesariya play chey",
        "యూట్యూబ్ లో కేసరియా ప్లే చెయ్",
        "youtube par kesariya chalao",
        "kesariya vey",
        "play kesariya",
    ],
)
def test_a_named_song_opens_the_top_video_and_confirms_it(text: str) -> None:
    started = NowPlaying("Kesariya", "", "Chrome", playing=True)
    router, timeline = build([NOTHING, NOTHING, started], resolver=Youtube(title="Kesariya"))
    result = router.run(parse(text))
    assert ("open", "https://www.youtube.com/watch?v=BddP6PYo2gs") in timeline.events
    assert result.ok and result.path == "resolved"
    assert result.said.startswith("Playing: Kesariya")


def test_a_telugu_song_confirms_even_when_the_transliterator_cannot_be_imported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The failure this was fixed for.

    On a machine where the romaniser could not be imported, the right video opened and
    the answer was "I could not confirm it started". Confirmation now reads the title of
    the video it opened, which needs no transliteration at all.
    """
    import drishti.media as media

    monkeypatch.setattr(media, "_latin", lambda _text: "")
    started = NowPlaying("Kesariya - Brahmastra", "", "Chrome", playing=True)
    router, _ = build(
        [NOTHING, NOTHING, started], resolver=Youtube(title="Kesariya - Brahmastra")
    )
    result = router.run(parse("యూట్యూబ్ లో కేసరియా ప్లే చెయ్"))
    assert result.ok and result.path == "resolved"
    assert result.said.startswith("Playing: Kesariya")


def test_a_different_video_does_not_confirm_by_title() -> None:
    """The title comparison must fail for the video that was already playing."""
    already = NowPlaying("Tum Hi Ho", "", "Chrome", playing=True)
    router, _ = build([already, already], resolver=Youtube(title="Kesariya - Brahmastra"))
    result = router.run(parse("youtube lo kesariya play chey"))
    assert not result.ok


def test_the_transliteration_fallback_reads_the_words() -> None:
    """The fallback the confirmation uses when the voice package cannot be imported."""
    from drishti.media import _transliterate

    assert _transliterate("కేసరియా") == "kesariya"
    assert _transliterate("केसरिया") == "kesariya"


def test_a_telugu_song_on_spotify_confirms_by_the_track_it_plays() -> None:
    """Spotify's search link carries no title, so this path confirms the way it always
    did - the track matching his words, across scripts."""
    playing = NowPlaying("Kesariya", "Arijit Singh", "Spotify", playing=True)
    router, _ = build([NOTHING, NOTHING, playing], foreground="Spotify")
    result = router.run(parse("spotify lo కేసరియా play chey"))
    assert result.ok and result.path == "spotify"


# -- a kind of music, not a title ------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "play something telugu",
        "telugu paata vey",
        "konchem telugu paatalu vey",
        "కొంచెం తెలుగు పాట వెయ్",
        "play something hindi",
        "hindi songs play chey",
    ],
)
def test_play_something_starts_a_playlist_rather_than_searching_the_words(text: str) -> None:
    playlist = NowPlaying("Top 30 Telugu Hits", "", "Chrome", playing=True)
    youtube = Youtube(title="Top 30 Telugu Hits")
    router, timeline = build([NOTHING, NOTHING, playlist], resolver=youtube)
    result = router.run(parse(text))
    assert youtube.asked and youtube.asked[0].endswith("hit songs jukebox"), youtube.asked
    assert result.ok and result.said.startswith("Playing: Top 30 Telugu Hits")


def test_a_mood_it_cannot_confirm_names_the_playlist_it_opened() -> None:
    router, timeline = build([NOTHING] * 8, resolver=Youtube(title="Top 30 Telugu Hits"))
    result = router.run(parse("play something telugu"))
    assert not result.ok
    assert result.said == OPENED_WATCH["en"].format(title="Top 30 Telugu Hits")


def test_a_mood_without_a_resolver_opens_the_search_and_never_claims_it_started() -> None:
    router, timeline = build([NOTHING] * 8, resolver=None)
    result = router.run(parse("play something telugu"))
    assert ("open", "https://www.youtube.com/results?search_query=telugu+hit+songs+jukebox") in timeline.events
    assert not result.ok
    assert result.said == OPENED_SEARCH["en"].format(app="YouTube", query="telugu hit songs jukebox")


def test_a_mood_on_spotify_uses_its_search_and_its_confirm_key() -> None:
    playing = NowPlaying("Telugu Hits", "", "Spotify", playing=True)
    router, timeline = build([NOTHING, NOTHING, playing], foreground="Spotify")
    result = router.run(parse("spotify lo telugu paata vey"))
    assert ("open", "spotify:search:telugu+hit+songs+jukebox") in timeline.events
    assert ("key", 0x0D) in timeline.events
    assert result.ok


# -- switching players mid-session -----------------------------------------


def test_switching_from_spotify_to_youtube_pauses_spotify_before_it_opens() -> None:
    """Two players play over each other. The pause reaches the session that is
    playing now, so it has to land before the new link opens, not after."""
    started = NowPlaying("Tum Hi Ho", "", "Chrome", playing=True)
    router, timeline = build([KESARIYA, NOTHING, started], resolver=Youtube(title="Tum Hi Ho"))
    result = router.run(parse("play tum hi ho on youtube"))
    assert timeline.events[0] == ("press", "pause", 1)
    assert timeline.events[1][0] == "open"
    assert result.ok


def test_switching_from_youtube_to_spotify_pauses_the_browser_first() -> None:
    playing = NowPlaying("Kesariya", "Arijit Singh", "Spotify", playing=True)
    router, timeline = build([YOUTUBE_TAB, NOTHING, playing], foreground="Spotify")
    result = router.run(parse("spotify lo kesariya play chey"))
    assert timeline.events[0] == ("press", "pause", 1)
    assert ("open", "spotify:search:kesariya") in timeline.events
    assert result.ok


def test_the_same_player_is_not_paused_between_two_songs() -> None:
    router, timeline = build([OTHER, KESARIYA], foreground="Spotify")
    result = router.run(parse("spotify lo kesariya play chey"))
    assert presses(timeline) == []
    assert result.ok


def test_a_play_in_a_named_app_makes_that_app_the_session_first() -> None:
    """The play key reaches the session that is playing now. Without making the
    named app the session first, "spotify lo paata vey" pauses YouTube."""
    router, timeline = build([YOUTUBE_TAB, PAUSED, KESARIYA])
    result = router.run(parse("spotify lo paata vey"))
    assert timeline.events[0] == ("press", "pause", 1)
    assert ("open", "spotify:") in timeline.events
    assert ("press", "play", 1) in timeline.events
    assert result.ok and result.path == "resume"


def test_a_play_in_an_app_that_did_not_become_the_session_says_what_is_showing() -> None:
    router, timeline = build([YOUTUBE_TAB, YOUTUBE_TAB])
    result = router.run(parse("spotify lo paata vey"))
    assert not result.ok
    expected = {
        sentence.format(app="Spotify", actual=YOUTUBE_TAB.line())
        for sentence in PLAYER_NOT_PLAYING.values()
    }
    assert result.said in expected


# -- where a wrong answer is worse than a refusal --------------------------


def test_play_with_nothing_playing_says_so_instead_of_reporting_a_tick() -> None:
    """A play key with no session does nothing at all. "Nothing playing" with a
    tick would say the request was carried out when it was not."""
    router, timeline = build(state=NOTHING)
    result = router.run(parse("play chey"))
    assert timeline.events == []
    assert not result.ok
    assert result.said in NOTHING_TO_RESUME.values()


def test_a_stop_the_player_ignores_is_paused_and_reported_paused() -> None:
    router, timeline = build([KESARIYA, KESARIYA, PAUSED])
    result = router.run(parse("stop the music"))
    assert [event[1] for event in presses(timeline)] == ["stop", "pause"]
    assert result.ok and result.said.startswith("Paused")


def test_a_stop_and_a_pause_the_player_ignores_says_it_is_still_playing() -> None:
    router, timeline = build([KESARIYA, KESARIYA, KESARIYA])
    result = router.run(parse("stop the music"))
    assert [event[1] for event in presses(timeline)] == ["stop", "pause"]
    assert not result.ok
    expected = {
        sentence.format(actual=KESARIYA.body()) for sentence in STILL_PLAYING.values()
    }
    assert result.said in expected
    assert "Playing: Playing" not in result.said


def test_pausing_with_nothing_playing_still_presses_nothing() -> None:
    router, timeline = build(state=NOTHING)
    result = router.run(parse("pause chey"))
    assert timeline.events == []
    assert not result.ok


# -- what the parse must not swallow --------------------------------------


@pytest.mark.parametrize(
    "text",
    ["open spotify", "play a game", "go back", "stop", "play", "vey", "next", "playlist add"],
)
def test_something_that_is_not_a_media_command_is_left_alone(text: str) -> None:
    assert parse(text) is None


def test_a_song_with_no_app_named_reaches_the_fast_path() -> None:
    """This used to be the bug: "play kesariya" parsed as a track, but the router
    had no app to name, so the lane refused it and the planner drove the screen."""
    assert lane("play kesariya") is not None
    assert route_for(parse("play kesariya")).path == "resolved"


def test_a_little_is_a_smaller_step_than_louder() -> None:
    assert presses_for(MediaCommand("volume_up"), KESARIYA) == VOLUME_STEP
    assert presses_for(MediaCommand("volume_up", amount="little"), KESARIYA) == VOLUME_STEP_LITTLE
    assert 1 < VOLUME_STEP_LITTLE < VOLUME_STEP


@pytest.mark.parametrize("table", [NOTHING_TO_RESUME, STILL_PLAYING, PLAYER_NOT_PLAYING])
def test_the_new_sentences_exist_in_all_four_languages(table: dict[str, str]) -> None:
    assert set(table) == {"en", "tenglish", "te", "hi"}
