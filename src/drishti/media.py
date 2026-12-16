"""Music and video: what is playing, and the keys that change it.

Music is the one job where the screen is the wrong route. A pause is not a click
on a button at some coordinates; it is the media key, which reaches whatever is
playing without a window being focused, without a screenshot, and without the
page having to be the front tab. So:

* `Transport` is the thing that changes playback. On Windows it is media keys.
* `SessionReader` is the thing that says what is playing. On Windows it is the
  system media transport controls (SMTC), which every serious player registers
  with, so we never have to guess from a window title.
* `parse` turns "spotify lo <song> play chey" into a command, in the four ways
  this user talks.
* `MediaRouter` runs a command and then *confirms* it from the session reader. If
  the track cannot be confirmed it says what is actually playing instead of
  claiming the request worked.

The rule that shapes the confirmation: never fake a match. A wrong "playing X"
is worse than an honest "still playing Y", because the first one makes the user
stop listening.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable, Iterable, Protocol

# ---------------------------------------------------------------------------
# What is playing
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class NowPlaying:
    """One snapshot from the session reader. Empty title means nothing playing."""

    title: str = ""
    artist: str = ""
    app: str = ""
    playing: bool = False

    @property
    def idle(self) -> bool:
        return not self.title.strip()

    def line(self) -> str:
        """The pill's one line. No track means say so, never invent one."""
        if self.idle:
            return "Nothing playing"
        body = self.title.strip()
        if self.artist.strip():
            body = f"{body} - {self.artist.strip()}"
        state = "Playing" if self.playing else "Paused"
        if self.app.strip():
            return f"{state}: {body} ({self.app.strip()})"
        return f"{state}: {body}"

    def matches(self, query: str) -> bool:
        """Is this the track the user asked for? Title or artist, loosely."""
        wanted = _fold(query)
        if not wanted:
            return False
        haystack = _fold(f"{self.title} {self.artist}")
        if wanted in haystack:
            return True
        # "kesariya" should match "Kesariya (From Brahmastra)"; a title with a
        # parenthetical is the same song. So do word-by-word containment.
        words = [word for word in wanted.split() if len(word) > 2]
        return bool(words) and all(word in haystack for word in words)


def _fold(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


class SessionReader(Protocol):
    """Says what is playing. Anything that can answer this is a reader."""

    def now_playing(self) -> NowPlaying: ...


@dataclass
class StaticSession:
    """A reader that returns a fixed snapshot, and records reads."""

    state: NowPlaying = NowPlaying()
    reads: int = 0

    def now_playing(self) -> NowPlaying:
        self.reads += 1
        return self.state


@dataclass
class ScriptedSession:
    """A reader that walks a script: one snapshot per read, then repeats the last.

    This is how a test proves that confirmation reads the *new* state rather than
    the state from before the command.
    """

    states: list[NowPlaying]
    reads: int = 0

    def now_playing(self) -> NowPlaying:
        index = min(self.reads, len(self.states) - 1)
        self.reads += 1
        return self.states[index] if self.states else NowPlaying()


_SMTC_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[void][Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,
      Windows.Media.Control, ContentType=WindowsRuntime]
$mgr = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync().GetAwaiter().GetResult()
$s = $mgr.GetCurrentSession()
if ($null -eq $s) { '{"title":"","artist":"","app":"","playing":false}'; exit 0 }
$info = $s.TryGetMediaPropertiesAsync().GetAwaiter().GetResult()
$playback = $s.GetPlaybackInfo()
$playing = $playback.PlaybackStatus -eq [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionPlaybackStatus]::Playing
[pscustomobject]@{
  title = [string]$info.Title
  artist = [string]$info.Artist
  app = [string]$s.SourceAppUserModelId
  playing = [bool]$playing
} | ConvertTo-Json -Compress
"""


@dataclass
class WindowsSession:
    """What is playing, through the system media transport controls.

    SMTC is the honest source: it is the same interface the volume flyout uses, so
    it names the track and the owning app instead of us reading a window title.
    Windows PowerShell 5.1 can project the WinRT types with no extra package, so
    this needs nothing installed.

    Unexecuted on this box: there is no Windows and no media session here.
    """

    timeout: float = 8.0

    def now_playing(self) -> NowPlaying:
        try:
            done = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", _SMTC_SCRIPT],
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return NowPlaying()
        return parse_smtc(done.stdout)


def parse_smtc(raw: str) -> NowPlaying:
    """Turn the SMTC JSON into a snapshot. Garbage in, 'nothing playing' out."""
    text = (raw or "").strip()
    if not text:
        return NowPlaying()
    try:
        data = json.loads(text.splitlines()[-1])
    except (ValueError, IndexError):
        return NowPlaying()
    if not isinstance(data, dict):
        return NowPlaying()
    return NowPlaying(
        title=str(data.get("title") or "").strip(),
        artist=str(data.get("artist") or "").strip(),
        app=_app_name(str(data.get("app") or "")),
        playing=bool(data.get("playing")),
    )


def _app_name(app_id: str) -> str:
    """`SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify` -> `Spotify`."""
    text = app_id.strip()
    if not text:
        return ""
    tail = text.split("!")[-1]
    if tail and not tail.startswith("App"):
        return tail
    head = text.split("!")[0].split("_")[0]
    return head.split(".")[-1] or head


# ---------------------------------------------------------------------------
# Changing playback
# ---------------------------------------------------------------------------

# Virtual-key codes. Volume keys change the system volume; media keys go to
# whichever app owns the session, so no window has to be focused.
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_STOP = 0xB2
VK_MEDIA_PLAY_PAUSE = 0xB3
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF

TRANSPORT_ACTIONS = (
    "play",
    "pause",
    "toggle",
    "next",
    "previous",
    "stop",
    "volume_up",
    "volume_down",
    "mute",
)

_KEY_FOR: dict[str, int] = {
    "play": VK_MEDIA_PLAY_PAUSE,
    "pause": VK_MEDIA_PLAY_PAUSE,
    "toggle": VK_MEDIA_PLAY_PAUSE,
    "next": VK_MEDIA_NEXT_TRACK,
    "previous": VK_MEDIA_PREV_TRACK,
    "stop": VK_MEDIA_STOP,
    "volume_up": VK_VOLUME_UP,
    "volume_down": VK_VOLUME_DOWN,
    "mute": VK_VOLUME_MUTE,
}

# The media keys toggle, they do not set. So a pause while already paused would
# start playback, and the honest fix is to look before pressing.
_IDEMPOTENT_CHECK: dict[str, str] = {"play": "playing", "pause": "paused"}


def key_code(action: str) -> int:
    """The virtual-key code for a transport action."""
    try:
        return _KEY_FOR[action]
    except KeyError:
        raise ValueError(f"unknown transport action {action!r}") from None


def press_count(action: str, state: NowPlaying) -> int:
    """How many times to press the key, given what is playing right now.

    Play while playing and pause while paused both press nothing: the key toggles,
    so pressing would do the opposite of what was asked. Everything else is one
    press, and a repeat count is handled by calling again.
    """
    key_code(action)
    if action in ("play", "pause") and not state.idle:
        wants_playing = action == "play"
        if state.playing == wants_playing:
            return 0
    return 1


class Transport(Protocol):
    def press(self, action: str, count: int = 1) -> None: ...


@dataclass
class RecordingTransport:
    """A transport that records what it was asked to do. Used by tests and demos."""

    pressed: list[tuple[str, int]] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.pressed is None:
            self.pressed = []

    def press(self, action: str, count: int = 1) -> None:
        key_code(action)
        self.pressed.append((action, count))


@dataclass
class WindowsTransport:
    """Media keys through SendInput, so playback changes with nothing focused.

    Unexecuted on this box: there is no Windows here. The mapping and the
    press-count arithmetic are tested; only the syscall is not.
    """

    def press(self, action: str, count: int = 1) -> None:
        code = key_code(action)
        if sys.platform != "win32":
            raise OSError("media keys need Windows")
        import ctypes

        user32 = ctypes.windll.user32
        for _ in range(max(0, count)):
            user32.keybd_event(code, 0, 0, 0)
            user32.keybd_event(code, 0, 2, 0)


# ---------------------------------------------------------------------------
# Commands, in the four ways this user talks
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MediaCommand:
    """A media instruction that has been understood."""

    action: str  # a transport action, or "play_track"
    app: str = ""
    query: str = ""
    language: str = "en"

    def line(self) -> str:
        if self.action == "play_track":
            where = f" on {self.app}" if self.app else ""
            return f"Play {self.query!r}{where}"
        return self.action.replace("_", " ")


_APP_WORDS = {
    "spotify": "Spotify",
    "youtube": "YouTube",
    "yt": "YouTube",
    "vlc": "VLC",
    "wynk": "Wynk",
    "gaana": "Gaana",
    "jiosaavn": "JioSaavn",
    "saavn": "JioSaavn",
    "prime music": "Prime Music",
    "apple music": "Apple Music",
    "chrome": "Chrome",
}

# Verb families. Telugu and Hindi appear in both scripts and romanised, because
# speech-to-text for this user produces either.
_NEXT = (
    "next", "next song", "next track", "skip", "skip song", "forward song",
    "taruvata", "taruvata paata", "tarvata paata", "taruvaata", "next paata",
    "tadupari", "తదుపరి", "తరువాత", "अगला", "अगली", "agla", "agli",
)
_PREVIOUS = (
    "previous", "previous song", "previous track", "last song", "go back a song",
    "mundu paata", "mundhu paata", "venuka paata", "kinda paata",
    "మునుపటి", "వెనుక", "पिछला", "पिछली", "pichla", "pichhla",
)
_STOP = (
    "stop", "stop music", "stop the music", "stop song", "stop playback", "band",
    "aapu", "aapandi", "aapey", "పాట ఆపు", "ఆపు", "ఆపండి", "संगीत बंद", "गाना बंद",
    "rok do", "band karo",
)
_PAUSE = (
    "pause", "pause music", "pause the song", "pause song", "hold the music",
    "aagipo", "aapi", "pause chey", "पॉज़", "रोको", "thoda ruko",
)
_PLAY = (
    "play", "resume", "continue", "unpause", "start the music", "music play",
    "play chey", "play cheyyi", "vaayu", "vaayinchu", "ప్లే", "వాయించు", "బజావ్",
    "चलाओ", "बजाओ", "bajao", "chalao",
)
_MUTE = (
    "mute", "mute the sound", "mute volume", "sound off", "silence",
    "mute chey", "mute cheyyi", "shabdam aapu", "మ్యూట్", "శబ్దం ఆపు", "म्यूट",
    "आवाज़ बंद", "awaaz band",
)
_VOLUME_UP = (
    "volume up", "louder", "increase volume", "turn it up", "turn up the volume",
    "sound up", "sound penchu", "volume penchu", "volume perugu", "shabdam penchu",
    "volume పెంచు", "శబ్దం పెంచు", "आवाज़ बढ़ाओ", "volume badhao", "awaaz badhao",
)
_VOLUME_DOWN = (
    "volume down", "quieter", "lower volume", "turn it down", "turn down the volume",
    "sound down", "sound taggu", "volume taggu", "volume thaggu", "shabdam taggu",
    "volume తగ్గించు", "శబ్దం తగ్గించు", "आवाज़ कम", "volume kam", "awaaz kam",
)

_FAMILIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("next", _NEXT),
    ("previous", _PREVIOUS),
    ("volume_up", _VOLUME_UP),
    ("volume_down", _VOLUME_DOWN),
    ("mute", _MUTE),
    ("stop", _STOP),
    ("pause", _PAUSE),
    ("play", _PLAY),
)

# Words that are part of a media phrase and must not end up in a track name.
_FILLER = (
    "please", "chey", "cheyyi", "cheyandi", "karo", "kijiye", "kar do", "lo", "mein",
    "me", "on", "the", "song", "paata", "paat", "gaana", "gana", "music", "track",
    "video", "పాట", "గానం", "गाना", "संगीत", "ప్లే", "cheyyu", "ఒక", "ek", "a", "an",
)

# Words that are only about media when something else says so.
_AMBIGUOUS_ALONE = frozenset({"play", "stop", "next", "previous"})

_MEDIA_CONTEXT = (
    "song", "music", "track", "playlist", "volume", "mute", "speaker", "audio",
    "paata", "పాట", "గానం", "గానా", "గీతం", "संगीत", "गाना", "sound", "shabdam",
    "శబ్దం", "आवाज़", "playlist", "spotify", "speaker", "resume",
)

# "play a game" is not a request for music. A play verb plus one of these is
# about something else, and the media parser stays out of it.
_NOT_MEDIA = frozenset({
    "game", "games", "chess", "ludo", "cricket", "match", "cards", "football",
    "video game", "puzzle", "hide and seek", "tag",
})


_PHRASE_CACHE: dict[str, re.Pattern[str]] = {}


def _phrase(phrase: str) -> re.Pattern[str]:
    """A phrase as a pattern. Latin phrases match whole words only, so 'play'
    does not fire inside 'playlist'."""
    cached = _PHRASE_CACHE.get(phrase)
    if cached is None:
        if re.fullmatch(r"[a-z0-9 ]+", phrase):
            cached = re.compile(r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(phrase))
        else:
            cached = re.compile(re.escape(phrase))
        _PHRASE_CACHE[phrase] = cached
    return cached


def _has(text: str, phrases: Iterable[str]) -> str | None:
    """The longest phrase present in the text, so 'next song' beats 'next'."""
    hits = [phrase for phrase in phrases if _phrase(phrase).search(text)]
    if not hits:
        return None
    return max(hits, key=len)


_NOW_PLAYING = re.compile(
    r"\b(what(?:'s| is) playing|whats playing|what song is this|which song is this)\b"
    r"|(?:emi|em|ఏమి|ఏం)\s*(?:play|paata|ప్లే|పాట)"
    r"|(?:kya|क्या)\s*(?:chal|चल)"
)


def parse(text: str, *, language: str = "") -> MediaCommand | None:
    """Understand a media instruction, or return None if it is not one.

    None is the important answer: "open Spotify" is a launcher job, and the media
    parser must not swallow it. Only a media verb, or a media verb plus a track
    name, becomes a MediaCommand.
    """
    raw = (text or "").strip()
    if not raw:
        return None
    lowered = _fold(raw)
    lang = language or _guess_language(raw)

    if _NOW_PLAYING.search(lowered):
        return MediaCommand("now", language=lang)

    app = ""
    for word, name in _APP_WORDS.items():
        if re.search(r"\b%s\b" % re.escape(word), lowered):
            app = name
            break

    action = ""
    for name, phrases in _FAMILIES:
        if _has(lowered, phrases):
            action = name
            break

    # "play X on Spotify" / "spotify lo X play chey": the verb decides, the rest
    # is the track. A media app named with a play verb is a request to play
    # something there, even when no track is named yet.
    if action == "":
        if app and any(word in lowered for word in ("open", "launch", "kholo", "teruvu")):
            return None  # launcher's job
        return None

    if action in ("play", "pause") and app:
        query = _track_from(raw, action=action, app=app)
        if query:
            return MediaCommand("play_track", app=app, query=query, language=lang)

    if action == "play":
        query = _track_from(raw, action=action, app=app)
        if query and not app and _fold(query) in _NOT_MEDIA:
            return None
        # "play kesariya" with no app is still a track request: it goes to
        # whatever is playing, or the browser's own search if nothing is.
        if query:
            return MediaCommand("play_track", app=app, query=query, language=lang)

    # A bare word that could be about something else is not a media command:
    # "stop" on its own means stop the agent, "play" could be a game, "next"
    # could be a slide. Those need a media word or an app name beside them.
    if action in _AMBIGUOUS_ALONE:
        hit = _has(lowered, dict(_FAMILIES)[action])
        has_context = bool(app) or any(
            _phrase(word).search(lowered) for word in _MEDIA_CONTEXT
        )
        # A phrase in Telugu or Hindi script is already unambiguous: nobody says
        # "ఆపు" about a slide. Only the shared Latin words need context.
        latin = hit is not None and bool(re.fullmatch(r"[a-z0-9 ]+", hit))
        if not has_context and (hit is None or (" " not in hit and latin)):
            return None

    return MediaCommand(action, app=app, language=lang)


def _guess_language(text: str) -> str:
    if re.search(r"[\u0c00-\u0c7f]", text):
        return "te"
    if re.search(r"[\u0900-\u097f]", text):
        return "hi"
    lowered = text.lower()
    tenglish = (
        "chey", "cheyyi", "aapu", "penchu", "taggu", "paata", "lo", "chudu",
        "వాయించు", "bajao", "badhao", "kam",
    )
    if any(word in lowered.split() for word in tenglish):
        return "tenglish"
    return "en"


def _track_from(text: str, *, action: str, app: str) -> str:
    """The words that are the track name, with the verbs and filler removed."""
    working = text.strip()
    for _name, phrases in _FAMILIES:
        hit = _has(_fold(working), phrases)
        if hit:
            working = re.sub(re.escape(hit), " ", working, flags=re.IGNORECASE)
    for word in _APP_WORDS:
        working = re.sub(r"\b%s\b" % re.escape(word), " ", working, flags=re.IGNORECASE)
    for word in sorted(_FILLER, key=len, reverse=True):
        working = re.sub(r"\b%s\b" % re.escape(word), " ", working, flags=re.IGNORECASE)
    working = re.sub(r"[.!?,]+", " ", working)
    return " ".join(working.split()).strip()


# ---------------------------------------------------------------------------
# Running a command, and confirming it
# ---------------------------------------------------------------------------

OPENING = {
    "en": "Opening {app}.",
    "tenglish": "{app} open chestunnanu.",
    "te": "{app} తెరుస్తున్నాను.",
    "hi": "{app} खोल रहा हूँ।",
}
UNCONFIRMED = {
    "en": "I could not confirm {query!r}. What is playing is: {actual}.",
    "tenglish": "{query!r} confirm cheyyaleka poyanu. Ippudu vastunnadi: {actual}.",
    "te": "{query!r} నిర్ధారించలేకపోయాను. ఇప్పుడు వస్తున్నది: {actual}.",
    "hi": "{query!r} की पुष्टि नहीं कर सका। अभी चल रहा है: {actual}।",
}
NOTHING = {
    "en": "Nothing is playing, so there is nothing to pause.",
    "tenglish": "Emi play avvatledu, so pause cheyyaniki emi ledu.",
    "te": "ఏమీ ప్లే అవ్వట్లేదు, ఆపడానికి ఏమీ లేదు.",
    "hi": "कुछ नहीं चल रहा, रोकने के लिए कुछ नहीं है।",
}


@dataclass
class MediaResult:
    """What happened, in words the pill can show, plus the state after."""

    ok: bool
    said: str
    state: NowPlaying
    pressed: tuple[tuple[str, int], ...] = ()

    @property
    def confirmed(self) -> bool:
        return self.ok


class MediaRouter:
    """Runs a media command against a transport and a session reader.

    The reader is read before and after, so a command reports the state it
    actually produced instead of the state the user hoped for.
    """

    def __init__(
        self,
        transport: Transport,
        session: SessionReader,
        *,
        open_app: Callable[[str], bool] | None = None,
        search_track: Callable[[str, str], bool] | None = None,
        settle: Callable[[int], None] | None = None,
    ) -> None:
        self.transport = transport
        self.session = session
        self.open_app = open_app
        self.search_track = search_track
        self._settle = settle or _no_wait

    def run(self, command: MediaCommand) -> MediaResult:
        if command.action == "now":
            state = self.session.now_playing()
            return MediaResult(True, state.line(), state)
        if command.action == "play_track":
            return self._play_track(command)
        before = self.session.now_playing()
        count = press_count(command.action, before)
        if count == 0:
            return MediaResult(True, before.line(), before)
        if before.idle and command.action in ("pause", "next", "previous", "stop"):
            return MediaResult(
                False,
                NOTHING.get(command.language, NOTHING["en"]),
                before,
            )
        self.transport.press(command.action, count)
        after = self.session.now_playing()
        return MediaResult(True, after.line(), after, ((command.action, count),))

    def _play_track(self, command: MediaCommand) -> MediaResult:
        pressed: list[tuple[str, int]] = []
        before = self.session.now_playing()

        # Already the right track: do not restart it. Resume if paused.
        if before.matches(command.query):
            if not before.playing:
                self.transport.press("play", 1)
                pressed.append(("play", 1))
                self._settle(400)
            return MediaResult(True, self.session.now_playing().line(), self.session.now_playing(),
                               tuple(pressed))

        if command.app and self.open_app is not None:
            self.open_app(command.app)
        if command.app and self.search_track is not None:
            self.search_track(command.app, command.query)
        elif self.search_track is not None:
            self.search_track("", command.query)

        # Give the player a moment to load the track before asking what plays.
        self._settle(1200)
        after = self.session.now_playing()

        if after.matches(command.query):
            if not after.playing:
                self.transport.press("play", 1)
                pressed.append(("play", 1))
                self._settle(400)
                after = self.session.now_playing()
            return MediaResult(True, after.line(), after, tuple(pressed))

        # Not confirmed. Say what is actually playing. Never claim the track.
        said = UNCONFIRMED.get(command.language, UNCONFIRMED["en"]).format(
            query=command.query, actual=after.line()
        )
        return MediaResult(False, said, after, tuple(pressed))


def _no_wait(_seconds: int) -> None:
    """Default settle: do nothing. Tests pass a recorder instead of sleeping."""
    return None


def router_for(
    transport: Transport | None = None,
    session: SessionReader | None = None,
    **kwargs: object,
) -> MediaRouter:
    """A router on this platform's real transport and reader, or injected ones."""
    if transport is None:
        transport = WindowsTransport()
    if session is None:
        session = WindowsSession()
    return MediaRouter(transport, session, **kwargs)  # type: ignore[arg-type]
