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
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Callable, Iterable, Protocol
from urllib.parse import quote_plus
from drishti import win_signatures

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

    def body(self) -> str:
        """The track itself: "Kesariya - Arijit Singh (Spotify)", with no state word.

        A sentence that already says whether it is playing needs this one, or the
        answer reads "Still playing: Playing: Kesariya".
        """
        if self.idle:
            return "Nothing playing"
        text = self.title.strip()
        if self.artist.strip():
            text = f"{text} - {self.artist.strip()}"
        if self.app.strip():
            text = f"{text} ({self.app.strip()})"
        return text

    def line(self) -> str:
        """The pill's one line. No track means say so, never invent one."""
        if self.idle:
            return "Nothing playing"
        state = "Playing" if self.playing else "Paused"
        return f"{state}: {self.body()}"

    def matches(self, query: str) -> bool:
        """Is this the track the user asked for? Title or artist, loosely."""
        wanted = _fold(query)
        if not wanted:
            return False
        haystack = _fold(f"{self.title} {self.artist}")
        if wanted in haystack:
            return True
        # He says "కేసరియా" and the player shows "Kesariya": the same word in two
        # scripts. Comparing only the script he spoke would report the right song
        # as unconfirmed, which is the failure the confirmation exists to avoid.
        latin = _latin(query)
        if latin and latin != wanted and (latin in haystack or _words_in(latin, haystack)):
            return True
        # "kesariya" should match "Kesariya (From Brahmastra)"; a title with a
        # parenthetical is the same song. So do word-by-word containment.
        return _words_in(wanted, haystack)


def _fold(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def _words_in(wanted: str, haystack: str) -> bool:
    """Every word of `wanted` longer than two letters appears in `haystack`."""
    words = [word for word in wanted.split() if len(word) > 2]
    return bool(words) and all(word in haystack for word in words)


def _latin(text: str) -> str:
    """A query written in an Indic script, as the same words in Latin.

    The romaniser is the one a transcript already goes through, so the comparison
    uses the same mapping the rest of the product does. It is imported here because
    a Latin query never needs it.
    """
    if not re.search(r"[\u0900-\u097f\u0c00-\u0c7f]", text or ""):
        return ""
    try:
        from drishti.voice.romanise import to_latin

        return _fold(to_latin(text))
    except Exception:
        # `drishti.voice` pulls in the streaming stack, and the audio path being
        # importable on this machine has nothing to do with a song title. Fall back to
        # the transliterator alone rather than reporting the right song as unconfirmed.
        return _fold(_transliterate(text))


def _transliterate(text: str) -> str:
    """The words in Latin, through the transliterator and nothing else."""
    try:
        import unicodedata

        from indic_transliteration import sanscript  # type: ignore[import-untyped]
        from indic_transliteration.sanscript import transliterate  # type: ignore[import-untyped]
    except Exception:
        return ""
    scheme = sanscript.TELUGU if re.search(r"[\u0c00-\u0c7f]", text) else sanscript.DEVANAGARI
    try:
        raw = transliterate(text, scheme, sanscript.ITRANS)
    except Exception:
        return ""
    plain = unicodedata.normalize("NFKD", raw)
    # Lowercased because this is only ever compared: ITRANS writes a long vowel as a
    # capital ("kesariyA") and the title it is compared against does not.
    return "".join(ch for ch in plain if ch.isascii()).lower()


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
# Not a transport action: the confirm key a player's own search box takes.
VK_RETURN = 0x0D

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


# One media volume key press moves the system volume by 2%. Pressed once, "volume
# up" is inaudible and reads as "it did not work", so the request is a step: five
# presses for "louder", two for "konchem penchu".
VOLUME_STEP = 5
VOLUME_STEP_LITTLE = 2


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


def presses_for(command: MediaCommand, state: NowPlaying) -> int:
    """How many key presses this command needs, not just whether it needs one.

    `press_count` answers the toggle question (should the key be pressed at all).
    A volume change also has a size, and the size is presses.
    """
    count = press_count(command.action, state)
    if command.action in ("volume_up", "volume_down") and count:
        return VOLUME_STEP_LITTLE if command.amount == "little" else VOLUME_STEP
    return count


class Transport(Protocol):
    def press(self, action: str, count: int = 1) -> None: ...

    def press_key(self, code: int) -> None: ...


@dataclass
class RecordingTransport:
    """A transport that records what it was asked to do. Used by tests and demos."""

    pressed: list[tuple[str, int]] = None  # type: ignore[assignment]
    keys: list[int] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.pressed is None:
            self.pressed = []
        if self.keys is None:
            self.keys = []

    def press(self, action: str, count: int = 1) -> None:
        key_code(action)
        self.pressed.append((action, count))

    def press_key(self, code: int) -> None:
        self.keys.append(code)


@dataclass
class WindowsTransport:
    """Media keys through SendInput, so playback changes with nothing focused.

    Unexecuted on this box: there is no Windows here. The mapping and the
    press-count arithmetic are tested; only the syscall is not.
    """

    def press(self, action: str, count: int = 1) -> None:
        self.press_key(key_code(action), count)

    def press_key(self, code: int, count: int = 1) -> None:
        if sys.platform != "win32":
            raise OSError("media keys need Windows")
        import ctypes

        user32 = ctypes.windll.user32
        win_signatures.declare(user32, "user32")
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
    # "playlist" when he said the word: it changes which deep link is the right
    # one, and it must not end up inside the search text.
    kind: str = ""
    # "little" when he said "konchem" or "thoda": a volume change is a number of
    # key presses, and "a little louder" is not the same request as "louder".
    amount: str = ""

    def line(self) -> str:
        if self.action == "now":
            return "what is playing"
        if self.action == "play_mood":
            where = f" on {self.app}" if self.app else ""
            return f"Play something {self.query}{where}"
        if self.action == "play_track":
            where = f" on {self.app}" if self.app else ""
            what = f"playlist {self.query!r}" if self.kind == "playlist" else repr(self.query)
            return f"Play {what}{where}"
        return self.action.replace("_", " ")


# The apps he names, in the letters his speech-to-text produces for each one: he
# says the app in English and the rest of the sentence in Telugu or Hindi, and
# whisper writes the app in that script when he says it that way. A name in a
# script is matched as a substring, because Telugu glues the case ending on
# ("యూట్యూబ్లో" is "in YouTube").
_APP_WORDS = {
    "spotify": "Spotify",
    "స్పాటిఫై": "Spotify",
    "స్పాటిఫాయ్": "Spotify",
    "स्पॉटिफ़ाई": "Spotify",
    "स्पॉटिफाई": "Spotify",
    "youtube music": "YouTube Music",
    "యూట్యూబ్ మ్యూజిక్": "YouTube Music",
    "यूट्यूब म्यूजिक": "YouTube Music",
    "youtube": "YouTube",
    "యూట్యూబ్": "YouTube",
    "యూట్యూబ": "YouTube",
    "यूट्यूब": "YouTube",
    "yt": "YouTube",
    "vlc": "VLC",
    "wynk": "Wynk",
    "గానా": "Gaana",
    "gaana": "Gaana",
    "jiosaavn": "JioSaavn",
    "saavn": "JioSaavn",
    "prime music": "Prime Music",
    "apple music": "Apple Music",
    "chrome": "Chrome",
}


def _in_text(text: str, word: str) -> bool:
    """Is `word` in `text`? A Latin word whole, a word in a script as a prefix."""
    if re.fullmatch(r"[a-z0-9 ]+", word):
        return re.search(r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(word), text) is not None
    return word in text


def _app_in(text: str) -> str:
    """The media app named in `text`. The longest name wins, so 'youtube music'
    is not read as 'youtube'."""
    hits = [(len(word), name) for word, name in _APP_WORDS.items() if _in_text(text, word)]
    return max(hits)[1] if hits else ""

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

# The everyday Tenglish and Hindi ways he actually says it, kept in one block so
# an addition is reviewable in one place instead of scattered through eight
# tuples. "vey" and "esey" are the Telugu imperatives for putting a song on, and
# "konchem" is the small volume change he asks for by default.
_MORE: dict[str, tuple[str, ...]] = {
    "next": (
        "paata maru", "maru paata", "song maru", "change the song", "change song",
        "next one", "inka paata",
    ),
    "previous": ("venakki paata", "venaka paata", "వెనక్కి", "पीछे"),
    "play": (
        "vey", "veyyi", "veyyandi", "esey", "eseyi", "paata vey", "song vey",
        "music vey", "వెయ్", "పెట్టు", "लगाओ", "सुनाओ", "chala do",
    ),
    "pause": ("konchem aapu", "aapesi", "ఆపేయి", "रोक दो"),
    "stop": ("paata aapesi", "music aapu", "music band", "बंद करो", "band kar do"),    "volume_up": (
        "konchem penchu", "koncham penchu", "jara penchu", "zara penchu",
        "konchem loud", "thoda badhao", "zara badhao",
    ),
    "volume_down": (
        "konchem taggu", "koncham taggu", "jara taggu", "zara taggu",
        "thoda kam", "zara kam",
    ),
}

_FAMILIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("next", _NEXT + _MORE["next"]),
    ("previous", _PREVIOUS + _MORE["previous"]),
    ("volume_up", _VOLUME_UP + _MORE["volume_up"]),
    ("volume_down", _VOLUME_DOWN + _MORE["volume_down"]),
    ("mute", _MUTE),
    # Pause is read before stop because the two share a Telugu verb: "konchem aapu"
    # is a pause and "paata aapu" is a stop, and the longer phrase has to win.
    ("pause", _PAUSE + _MORE["pause"]),
    ("stop", _STOP + _MORE["stop"]),
    ("play", _PLAY + _MORE["play"]),
)

# Words that are part of a media phrase and must not end up in a track name.
# The postpositions are here because the sentence is Telugu or Hindi around an
# English app name: "youtube par kesariya chalao" is a song, not a song called
# "par kesariya".
_FILLER = (
    "please", "chey", "cheyyi", "cheyandi", "karo", "kijiye", "kar do", "lo", "mein",
    "me", "on", "the", "song", "paata", "paat", "gaana", "gana", "music", "track",
    "video", "పాట", "గానం", "गाना", "संगीत", "ప్లే", "cheyyu", "ఒక", "ek", "a", "an",
    # Telugu: the imperative endings and the case endings that ride the app name.
    "చెయ్", "చేయి", "చెయ్యి", "చెయ్యండి", "కో", "లో", "పై", "నుంచి", "వెయ్",
    # Hindi: the same, plus the postpositions his sentences put after the app.
    "करो", "कर", "दो", "चलाओ", "बजाओ", "पर", "में", "से", "को",
    # Romanised Hindi postpositions.
    "par", "pe", "se", "ka", "ki", "ke", "wala", "wali",
    # A named playlist is a kind, not part of the search text.
    "playlist", "प्लेलिस्ट", "ప్లేలిస్ట్", "प्लेलिस्ट्",
    # "play something telugu": "something" is the sentence's glue. Without this
    # the track came out as "something telugu" and the search found nothing.
    "something", "songs", "paatalu", "edaina", "emaina", "ఏదైనా", "कुछ", "कोई",
    # "konchem telugu paata vey" is still a mood: the size word is the sentence's,
    # not the music's. Telugu writes the plural onto the word, so the plural is
    # dropped before the singular, or "పాటలు" leaves "లు" behind.
    "konchem", "koncham", "jara", "zara", "thoda", "పాటలు", "పాటల", "గీతాలు",
    "కొంచెం", "కొంచం",
)

# "open spotify and play kesariya" is one request to play, not a launcher job.
# These words are the joining half of that sentence.
_OPENING_WORDS = (
    "open", "opens", "launch", "kholo", "khol", "kholke", "chesi", "cheyyi", "karke",
    "తెరిచి", "తెరిచే", "खोल", "खोलो", "खोलकर",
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

# "a little louder" and "louder" are different requests: a volume key moves the
# system volume by 2%, so the size of the change is the number of presses.
_LITTLE = (
    "konchem", "koncham", "kontha", "jara", "zara", "thoda", "thoda sa",
    "a little", "little", "కొంచెం", "కొంచం", "जरा", "थोड़ा", "थोड़ा सा",
)

# "play something Telugu" asks for a kind of music, not a track called "something
# telugu". A mood is a search that returns a long playlist video rather than one
# song, which is what "something" means; measured on the build box on 18 December
# 2026, the top result for "telugu hit songs jukebox" is a 30-song Telugu playlist.
MOODS: dict[str, tuple[str, ...]] = {
    "telugu": ("telugu", "telugu songs", "telugu paatalu", "tollywood", "తెలుగు", "తెలుగు పాటలు", "तेलुगु"),
    "hindi": ("hindi", "hindi songs", "bollywood", "हिंदी", "बॉलीवुड"),
    "english": ("english", "english songs", "western"),
}

# The query a mood becomes: the one a person would type, not a curated playlist we
# do not maintain. Each of these resolved to a long playlist video on the build box.
MOOD_QUERY = {
    "telugu": "telugu hit songs jukebox",
    "hindi": "hindi hit songs jukebox",
    "english": "english hit songs playlist",
}


def _mood_in(text: str) -> str:
    """The kind of music `text` names, when it names one and nothing else."""
    folded = _fold(text)
    if not folded:
        return ""
    for mood, words in MOODS.items():
        if folded in words:
            return mood
    return ""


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

    app = _app_in(lowered)
    kind = "playlist" if _in_text(lowered, "playlist") or any(
        word in lowered for word in ("प्लेलिस्ट", "ప్లేలిస్ట్")
    ) else ""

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
            return _playing(query, app=app, language=lang, kind=kind)

    if action == "play":
        query = _track_from(raw, action=action, app=app)
        if query and not app and _fold(query) in _NOT_MEDIA:
            return None
        # "play kesariya" with no app is still a track request: it goes to
        # whatever is playing, or the browser's own search if nothing is.
        if query:
            return _playing(query, app=app, language=lang, kind=kind)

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

    return MediaCommand(action, app=app, language=lang, amount=_amount(action, lowered))


def _playing(query: str, *, app: str, language: str, kind: str) -> MediaCommand:
    """A named thing to play: a kind of music when it names one, else a track."""
    mood = _mood_in(query)
    if mood:
        return MediaCommand("play_mood", app=app, query=mood, language=language, kind="mood")
    return MediaCommand("play_track", app=app, query=query, language=language, kind=kind)


def _amount(action: str, text: str) -> str:
    """How big a volume change was asked for: "little" when he said so."""
    if action not in ("volume_up", "volume_down"):
        return ""
    return "little" if any(_phrase(word).search(text) for word in _LITTLE) else ""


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


def _drop(word: str, text: str) -> str:
    """Remove one filler word from `text`, whole-word in Latin and by prefix in
    a script (Telugu carries its case ending on the end of the word)."""
    if re.fullmatch(r"[a-z0-9 ]+", word):
        return re.sub(r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(word), " ", text, flags=re.IGNORECASE)
    return text.replace(word, " ")


def _track_from(text: str, *, action: str, app: str) -> str:
    """The words that are the track name, with the verbs and filler removed."""
    working = text.strip()
    for _name, phrases in _FAMILIES:
        hit = _has(_fold(working), phrases)
        if hit:
            working = re.sub(re.escape(hit), " ", working, flags=re.IGNORECASE)
    for word in sorted(_APP_WORDS, key=len, reverse=True):
        working = _drop(word, working)
    for word in sorted(_FILLER, key=len, reverse=True):
        working = _drop(word, working)
    if app:
        # "open spotify and play X" / "spotify open chesi X play chey": the
        # opening words are the sentence's glue, not the song's name.
        for word in sorted(_OPENING_WORDS, key=len, reverse=True):
            working = _drop(word, working)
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
NOTHING_TO_RESUME = {
    "en": "Nothing is playing, so there is nothing to resume. Name a song and I will start it.",
    "tenglish": "Emi play avvatledu, resume cheyyaniki emi ledu. Paata peru cheppu, nenu start chesta.",
    "te": "ఏమీ ప్లే అవ్వట్లేదు, రెజ్యూమ్ చేయడానికి ఏమీ లేదు. పాట పేరు చెప్పు, నేను మొదలుపెడతాను.",
    "hi": "कुछ नहीं चल रहा, फिर से शुरू करने के लिए कुछ नहीं है। गाने का नाम बताओ, मैं शुरू कर दूँगा।",
}
STILL_PLAYING = {
    "en": "The stop key did not take, and pause did not either. Still playing: {actual}.",
    "tenglish": "Stop key pani cheyyaledu, pause kuda. Inka vastunnadi: {actual}.",
    "te": "స్టాప్ కీ పని చేయలేదు, పాజ్ కూడా. ఇంకా వస్తున్నది: {actual}.",
    "hi": "स्टॉप कुंजी काम नहीं आई, पॉज़ भी नहीं। अभी भी चल रहा है: {actual}।",
}
PLAYER_NOT_PLAYING = {
    "en": "I opened {app}, but the system is showing {actual}.",
    "tenglish": "{app} open chesanu, kani system lo {actual} chupistundi.",
    "te": "{app} తెరిచాను, కానీ సిస్టమ్ లో {actual} చూపిస్తోంది.",
    "hi": "{app} खोल दिया, पर सिस्टम {actual} दिखा रहा है।",
}


@dataclass
class MediaResult:
    """What happened, in words the pill can show, plus the state after."""

    ok: bool
    said: str
    state: NowPlaying
    pressed: tuple[tuple[str, int], ...] = ()
    # Which route served it and what it cost: a media key and a browser trip are
    # both "worked", and only these two fields tell them apart afterwards.
    path: str = ""
    ms: int = 0
    title: str = ""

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
        launcher: "Launcher | None" = None,
        resolver: "TrackResolver | None" = None,
        foreground: "Foreground | None" = None,
        confirm_key: bool = True,
        open_app: Callable[[str], bool] | None = None,
        search_track: Callable[[str, str], bool] | None = None,
        settle: Callable[[int], None] | None = None,
    ) -> None:
        self.transport = transport
        self.session = session
        # The fast path needs a way to open a link. Without one - a test that only
        # wants the keys, or a caller that still passes the old callbacks - the
        # router keeps the app-open-and-search route it had.
        self.launcher = launcher
        self.resolver = resolver
        self.foreground = foreground
        self.confirm_key = confirm_key
        self.open_app = open_app
        self.search_track = search_track
        self._settle = settle or _no_wait

    def run(self, command: MediaCommand) -> MediaResult:
        """Run one command, and stamp which route served it and what it cost."""
        started = time.monotonic()
        result = self._run(command)
        result.ms = int((time.monotonic() - started) * 1000)
        if not result.path:
            result.path = "keys" if command.action in _KEY_FOR else "read"
        return result

    def _run(self, command: MediaCommand) -> MediaResult:
        if command.action == "now":
            state = self.session.now_playing()
            return MediaResult(True, state.line(), state)
        if command.action == "play_track":
            return self._play_track(command)
        if command.action == "play_mood":
            return self._play_mood(command)
        before = self.session.now_playing()
        if command.action == "play" and command.app:
            return self._resume_in(command, before)
        count = presses_for(command, before)
        if count == 0:
            return MediaResult(True, before.line(), before)
        if before.idle and command.action == "play":
            # A play key with no session does nothing at all, and reporting the
            # idle line with a tick would say the request was carried out.
            return MediaResult(
                False,
                NOTHING_TO_RESUME.get(command.language, NOTHING_TO_RESUME["en"]),
                before,
            )
        if before.idle and command.action in ("pause", "next", "previous", "stop"):
            return MediaResult(
                False,
                NOTHING.get(command.language, NOTHING["en"]),
                before,
            )
        if command.action == "stop":
            return self._stop(command, before)
        self.transport.press(command.action, count)
        after = self.session.now_playing()
        return MediaResult(True, after.line(), after, ((command.action, count),))

    def _stop(self, command: MediaCommand, before: NowPlaying) -> MediaResult:
        """Stop, and if the player ignores it, pause it and say what is still playing.

        The stop key is a request, not a guarantee: several players treat it as
        pause and a few ignore it. Reporting "stopped" off one key would be the same
        lie as claiming a track that never started.
        """
        pressed: list[tuple[str, int]] = [("stop", 1)]
        self.transport.press("stop", 1)
        after = self.session.now_playing()
        if after.playing:
            pressed.append(("pause", 1))
            self.transport.press("pause", 1)
            self._settle(400)
            after = self.session.now_playing()
        if after.playing:
            said = STILL_PLAYING.get(command.language, STILL_PLAYING["en"]).format(actual=after.body())
            return MediaResult(False, said, after, tuple(pressed), path="keys")
        return MediaResult(True, after.line(), after, tuple(pressed), path="keys")

    def _play_track(self, command: MediaCommand) -> MediaResult:
        """A named track: the fast path when there is a launcher, else the old one."""
        if self.launcher is not None:
            return self._play_track_fast(command)
        return self._play_track_callback(command)

    def _play_track_callback(self, command: MediaCommand) -> MediaResult:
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

    # -- the fast path ------------------------------------------------------

    def _play_track_fast(self, command: MediaCommand) -> MediaResult:
        """A named track without the screen: a deep link, then the session reader.

        The whole point is that no window has to be found, clicked or scrolled: a
        watch URL starts the video, the player's own search link puts the query in
        front of the app, and the media keys change playback. What the fast path
        cannot do is pretend: every path here ends at the session reader, and a
        track it cannot see is reported as the search it actually opened.
        """
        assert self.launcher is not None
        before = self.session.now_playing()
        pressed: list[tuple[str, int]] = []

        # Already the right track: do not restart it. Resume if paused.
        if before.matches(command.query):
            if not before.playing:
                self.transport.press("play", 1)
                pressed.append(("play", 1))
                self._settle(400)
            after = self.session.now_playing()
            return MediaResult(True, after.line(), after, tuple(pressed), path="already")

        # No app named is still a request: it goes to the player that is playing,
        # or to YouTube, which needs nothing installed and starts from a watch URL.
        # Falling through to a sentence about an unnamed player is what made
        # "play kesariya" - his shortest sentence - do nothing at all.
        app = command.app or self._player_playing(before) or YOUTUBE
        served = ""
        title = ""
        try:
            if app in _BROWSER_MEDIA:
                if app == YOUTUBE and self.resolver is not None:
                    found = self.resolver.resolve(command.query)
                    if found is not None:
                        self._yield_to(before, app, pressed)
                        self.launcher.open_uri(found.url)
                        served, title = "resolved", found.title
                if not served:
                    self._yield_to(before, app, pressed)
                    self.launcher.open_uri(search_url(app, command.query))
                    served = "search"
            elif app == SPOTIFY:
                self._yield_to(before, app, pressed)
                self.launcher.open_uri(spotify_uri(command.query, command.kind))
                served = "spotify"
                self._settle(600)
                # The desktop client's search box takes the query, and its own
                # confirm key plays the top result. Pressed only when Spotify owns
                # the focus: a stray Enter lands in whatever does.
                if (
                    self.confirm_key
                    and self.foreground is not None
                    and _same_app(self.foreground.app(), SPOTIFY)
                ):
                    self.transport.press_key(VK_RETURN)
            else:
                said = NO_FAST_PATH.get(command.language, NO_FAST_PATH["en"]).format(app=app)
                return MediaResult(False, said, before, (), path="refused")
        except OSError:
            said = CANNOT_OPEN.get(command.language, CANNOT_OPEN["en"]).format(app=app or "the player")
            return MediaResult(False, said, before, (), path="failed")

        after = self._confirm(command.query, title=title)
        if after.matches(command.query) or shows_video(after, title):
            if not after.playing:
                self.transport.press("play", 1)
                pressed.append(("play", 1))
                self._settle(400)
                after = self.session.now_playing()
            return MediaResult(True, after.line(), after, tuple(pressed), path=served, title=title)

        if served == "resolved" and title:
            said = OPENED_WATCH.get(command.language, OPENED_WATCH["en"]).format(title=title)
        else:
            said = OPENED_SEARCH.get(command.language, OPENED_SEARCH["en"]).format(
                app=app or "the player", query=command.query
            )
        return MediaResult(False, said, after, tuple(pressed), path=served, title=title)

    def _confirm(self, query: str, tries: int = 6, step: int = 300, title: str = "") -> NowPlaying:
        """Read the session until it shows what was asked for, or give up and say what is there.

        Two things count as confirmation: the session matching his words, and the
        session showing the video whose title we just read off YouTube. The second one
        is what makes a play in Telugu or Hindi script confirmable at all.
        """
        state = self.session.now_playing()
        for _ in range(max(0, tries - 1)):
            if state.matches(query) or shows_video(state, title):
                return state
            self._settle(step)
            state = self.session.now_playing()
        return state

    # -- the player that is playing, and the one about to start --------------

    def _player_playing(self, state: NowPlaying) -> str:
        """The player that owns the session now, when it is one we can drive.

        This is what makes "play kesariya" with no app named land where the music
        already is: Spotify if Spotify is playing, YouTube if a browser is.
        """
        if state.idle:
            return ""
        player = player_of(state.app)
        if player == SPOTIFY:
            return SPOTIFY
        if player == "browser":
            return YOUTUBE
        return ""

    def _yield_to(self, state: NowPlaying, app: str, pressed: list[tuple[str, int]]) -> None:
        """Pause the player that is playing when `app` is about to start another one.

        Opening a second player does not stop the first: Spotify keeps playing under
        a YouTube tab and the user hears both. The media key reaches the session that
        is playing now, so the pause has to come before the new link opens - after
        it, the same key would pause the thing that was just started.
        """
        if not needs_yield(state, app):
            return
        self.transport.press("pause", 1)
        pressed.append(("pause", 1))
        self._settle(300)

    def _resume_in(self, command: MediaCommand, before: NowPlaying) -> MediaResult:
        """"spotify lo paata vey" with no song named: open that player and start it.

        The play key reaches the session that is playing now, so a play with an app
        named has to make that app the session first. Without that, the key toggles
        whatever was playing: "spotify lo paata vey" while YouTube played paused
        YouTube.
        """
        assert self.launcher is not None
        app = command.app
        pressed: list[tuple[str, int]] = []
        uri = app_uri(app)
        if not uri:
            said = NO_FAST_PATH.get(command.language, NO_FAST_PATH["en"]).format(app=app)
            return MediaResult(False, said, before, (), path="refused")
        state = before
        try:
            self._yield_to(before, app, pressed)
            self.launcher.open_uri(uri)
            self._settle(1200)
            state = self.session.now_playing()
            if in_app(state, app) and not state.playing:
                self.transport.press("play", 1)
                pressed.append(("play", 1))
                self._settle(400)
                state = self.session.now_playing()
        except OSError:
            said = CANNOT_OPEN.get(command.language, CANNOT_OPEN["en"]).format(app=app)
            return MediaResult(False, said, before, (), path="failed")
        if in_app(state, app):
            return MediaResult(True, state.line(), state, tuple(pressed), path="resume")
        said = PLAYER_NOT_PLAYING.get(command.language, PLAYER_NOT_PLAYING["en"]).format(
            app=app, actual=state.line()
        )
        return MediaResult(False, said, state, tuple(pressed), path="resume")

    def _play_mood(self, command: MediaCommand) -> MediaResult:
        """A kind of music rather than a title: start a long playlist and say what did.

        There is no title to match, so the confirmation is that playback started: a
        session that was not playing before, or a different track from the one that
        was. That is the honest test for "play something Telugu".
        """
        assert self.launcher is not None
        before = self.session.now_playing()
        pressed: list[tuple[str, int]] = []
        app = command.app or self._player_playing(before) or YOUTUBE
        query = MOOD_QUERY.get(command.query, command.query)
        served = ""
        title = ""
        try:
            if app in _BROWSER_MEDIA:
                found = (
                    self.resolver.resolve(query)
                    if app == YOUTUBE and self.resolver is not None
                    else None
                )
                self._yield_to(before, app, pressed)
                if found is not None:
                    self.launcher.open_uri(found.url)
                    served, title = "resolved", found.title
                else:
                    self.launcher.open_uri(search_url(app, query))
                    served = "search"
            elif app == SPOTIFY:
                self._yield_to(before, app, pressed)
                self.launcher.open_uri(spotify_uri(query))
                served = "spotify"
                self._settle(600)
                if (
                    self.confirm_key
                    and self.foreground is not None
                    and _same_app(self.foreground.app(), SPOTIFY)
                ):
                    self.transport.press_key(VK_RETURN)
            else:
                said = NO_FAST_PATH.get(command.language, NO_FAST_PATH["en"]).format(app=app)
                return MediaResult(False, said, before, (), path="refused")
        except OSError:
            said = CANNOT_OPEN.get(command.language, CANNOT_OPEN["en"]).format(app=app or "the player")
            return MediaResult(False, said, before, (), path="failed")

        after = self._confirm_playing(before)
        if started(before, after) or shows_video(after, title):
            return MediaResult(True, after.line(), after, tuple(pressed), path=served, title=title)
        if title:
            said = OPENED_WATCH.get(command.language, OPENED_WATCH["en"]).format(title=title)
        else:
            said = OPENED_SEARCH.get(command.language, OPENED_SEARCH["en"]).format(app=app, query=query)
        return MediaResult(False, said, after, tuple(pressed), path=served, title=title)

    def _confirm_playing(self, before: NowPlaying) -> NowPlaying:
        """Read until something started that was not playing before, or give up."""
        state = self.session.now_playing()
        for _ in range(CONFIRM_TRIES - 1):
            if started(before, state):
                return state
            self._settle(300)
            state = self.session.now_playing()
        return state


def _no_wait(_seconds: int) -> None:
    """Default settle: do nothing. Tests pass a recorder instead of sleeping."""
    return None


def router_for(
    transport: Transport | None = None,
    session: SessionReader | None = None,
    launcher: "Launcher | None" = None,
    resolver: "TrackResolver | None" = None,
    foreground: "Foreground | None" = None,
    **kwargs: object,
) -> MediaRouter:
    """A router on this platform's real parts, or the ones passed in.

    The defaults are the Windows ones: media keys, the system media session, the
    shell's protocol handler, and a YouTube search page read over HTTPS. A caller
    that wants the old callback route passes no launcher.
    """
    if transport is None:
        transport = WindowsTransport()
    if session is None:
        session = WindowsSession()
    return MediaRouter(
        transport,
        session,
        launcher=launcher if launcher is not None else WindowsLauncher(),
        resolver=resolver if resolver is not None else YouTubeResolver(),
        foreground=foreground if foreground is not None else WindowsForeground(),
        **kwargs,  # type: ignore[arg-type]
    )


# ---------------------------------------------------------------------------
# The fast path: what serves each command, and what it costs
# ---------------------------------------------------------------------------

# Milliseconds from the instruction reaching this module to the answer the pill
# shows. Two are measured (the YouTube search page, 651-1484 ms over three
# queries on the build box); the rest are the shape of the call they describe and
# are estimates until they run on his laptop, which is what `drishti media
# --selftest --keys` is for. Stated as a number because "fast" is not a unit.
KEYS_MS = 40  # one SendInput key pair: no window, no screenshot, no frame
SMTC_READ_MS = 700  # an SMTC read is a PowerShell start-up, which dominates it
URI_MS = 300  # os.startfile -> the shell's protocol handler
RESOLVE_MS = 900  # measured: 651-1484 ms for youtube.com/results
SETTLE_MS = 900  # a player loading a page and starting to play
CONFIRM_TRIES = 6  # reads after a deep link, 300 ms apart, before giving up

YOUTUBE = "YouTube"
YOUTUBE_MUSIC = "YouTube Music"
SPOTIFY = "Spotify"

# The two players whose playback starts from a page rather than from the app's own
# search: a watch URL autoplays, and a search page does not.
_BROWSER_MEDIA = frozenset({YOUTUBE, YOUTUBE_MUSIC})

# The browsers a YouTube tab lives in. The session reader names the process, not the
# site, so a YouTube video reports "Chrome" and a Spotify track reports "Spotify".
_BROWSERS = (
    "chrome", "chromium", "msedge", "microsoft edge", "edge", "firefox", "brave",
    "opera", "vivaldi", "safari", "librewolf",
)


# The app's own entry point, for a play with no song named: opening it is what makes
# it the session the play key reaches.
APP_URI = {
    SPOTIFY: "spotify:",
    YOUTUBE: "https://www.youtube.com",
    YOUTUBE_MUSIC: "https://music.youtube.com",
}


def app_uri(app: str) -> str:
    """The URI that opens `app`, or "" for one we have no entry point for."""
    return APP_URI.get(app, "")


def player_of(app: str) -> str:
    """Which player an app name belongs to: Spotify, a browser, or itself."""
    folded = _fold(app)
    if not folded:
        return ""
    if folded.startswith("spotify"):
        return SPOTIFY
    if any(word in folded for word in _BROWSERS):
        return "browser"
    return folded


def in_app(state: NowPlaying, app: str) -> bool:
    """Is the session playing now owned by `app`? A browser tab counts for the site."""
    if state.idle or not app:
        return False
    mine = player_of(state.app)
    if mine == player_of(app):
        return True
    return app in _BROWSER_MEDIA and mine == "browser"


def needs_yield(state: NowPlaying, app: str) -> bool:
    """Does the player that is playing have to be paused before `app` starts?

    Two different players would play over each other: Spotify keeps going under a
    YouTube tab. And the same browser is still a new tab: the video playing now
    keeps playing under the one about to start.
    """
    if state.idle or not state.playing:
        return False
    if player_of(state.app) != player_of(app):
        return True
    return app in _BROWSER_MEDIA


def shows_video(state: NowPlaying, title: str) -> bool:
    """Is the session showing the video we just opened?

    A resolved play knows the video's title, because YouTube's own page gave it to us,
    and the session reports the title of what is playing. So the confirmation compares
    two titles instead of comparing his words to a title: the words may be in Telugu or
    Hindi script and the title is in Latin, and a confirmation that depends on
    transliterating them is a confirmation that can fail for a reason that has nothing
    to do with whether the song started.
    """
    if state.idle or not title:
        return False
    shown = _fold(state.title)
    wanted = _fold(title)
    if not shown or not wanted:
        return False
    if shown.startswith(wanted) or wanted.startswith(shown):
        return True
    # A browser's session title sometimes carries the site's name on the end, and a
    # player's sometimes carries the channel: three words of the video's own title is
    # specific enough to be the same video and loose enough to survive that.
    words = wanted.split()
    return len(words) >= 3 and shown.startswith(" ".join(words[:3]))


def started(before: NowPlaying, after: NowPlaying) -> bool:
    """Did a mood request actually start something?

    There is no title to match, so the test is playback: a session that was not
    playing before, or a different track from the one that was.
    """
    if after.idle or not after.playing:
        return False
    return not before.playing or after.title != before.title

# A YouTube watch URL is what makes the difference between "opened a search" and
# "playing": the player starts the video, so nothing has to be clicked.
WATCH_URL = "https://www.youtube.com/watch?v="


def search_url(app: str, query: str) -> str:
    """The player's own search page for `query`, or "" for an app with none."""
    if app == YOUTUBE_MUSIC:
        return "https://music.youtube.com/search?q=" + quote_plus(query)
    if app == YOUTUBE:
        return "https://www.youtube.com/results?search_query=" + quote_plus(query)
    return ""


# A Spotify URI for the thing he named: an id or a URI plays directly, and a name
# becomes the app's own search, which is the closest thing Spotify offers without
# an API key.
_SPOTIFY_ITEM = re.compile(
    r"^(?:https?://open\.spotify\.com/)?(track|playlist|album|artist|episode)[/:]([A-Za-z0-9]{16,})$"
)


def spotify_uri(query: str, kind: str = "") -> str:
    """The Spotify deep link for a named track, playlist or search."""
    text = (query or "").strip()
    found = _SPOTIFY_ITEM.match(text)
    if found:
        return f"spotify:{found[1]}:{found[2]}"
    if text.startswith("spotify:"):
        return text
    return "spotify:search:" + quote_plus(text)


@dataclass(frozen=True)
class Route:
    """Which path serves a command, what it costs, and what it cannot do."""

    path: str  # keys | read | resolved | search | spotify | planner
    cost_ms: int
    ceiling_ms: int
    detail: str

    @property
    def fast(self) -> bool:
        return self.path != "planner"


def route_for(command: MediaCommand, *, can_resolve: bool = True) -> Route:
    """The path that serves `command`, before anything is done.

    This is the answer to "what does this cost": a volume change is one key, and a
    named song on YouTube is a search page, a watch URL and a read of the session.
    """
    if command.action == "now":
        return Route("read", SMTC_READ_MS, SMTC_READ_MS, "one read of the system media session")
    if command.action in _KEY_FOR:
        if command.action in ("play", "pause"):
            # The key toggles, so the state has to be read before it is pressed.
            return Route(
                "keys",
                SMTC_READ_MS + KEYS_MS,
                SMTC_READ_MS + KEYS_MS,
                "one media key, after reading whether it is playing (the key toggles)",
            )
        return Route("keys", KEYS_MS, KEYS_MS, "one media key; nothing has to be focused")
    if command.action in ("play_track", "play_mood"):
        # No app named is still a request, and YouTube is the player that needs
        # nothing installed and starts from a watch URL.
        app = command.app or YOUTUBE
        if app == YOUTUBE and can_resolve:
            return Route(
                "resolved",
                RESOLVE_MS + URI_MS + SETTLE_MS,
                RESOLVE_MS + URI_MS + SETTLE_MS + CONFIRM_TRIES * 300 + SMTC_READ_MS,
                "YouTube's search page -> the top video's watch URL -> the player starts it",
            )
        if app in _BROWSER_MEDIA:
            return Route(
                "search",
                URI_MS + SETTLE_MS,
                URI_MS + SETTLE_MS + CONFIRM_TRIES * 300 + SMTC_READ_MS,
                f"{app}'s search page; the first result needs a click",
            )
        if app == SPOTIFY:
            return Route(
                "spotify",
                URI_MS + 600 + SETTLE_MS,
                URI_MS + 600 + SETTLE_MS + CONFIRM_TRIES * 300 + SMTC_READ_MS,
                "Spotify's own search deep link, then its top result",
            )
        return Route("planner", 0, 0, "no fast path for this player: the planner drives the screen")
    return Route("planner", 0, 0, "not a media command")


def lane(text: str, *, can_resolve: bool = True) -> MediaCommand | None:
    """The media command `text` is, when a fast path can serve it.

    The session asks this before it plans anything. None means "not mine": either
    it is not a media instruction, or the player it names has no fast path and the
    planner should drive the screen as it always did.
    """
    command = parse(text)
    if command is None:
        return None
    if not route_for(command, can_resolve=can_resolve).fast:
        return None
    return command


# -- opening a link ---------------------------------------------------------


class Launcher(Protocol):
    """Hands a URI to the operating system."""

    def open_uri(self, uri: str) -> None: ...


@dataclass
class RecordingLauncher:
    """A launcher that records what it was asked to open."""

    opened: list[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.opened is None:
            self.opened = []

    def open_uri(self, uri: str) -> None:
        self.opened.append(uri)


@dataclass
class WindowsLauncher:
    """`os.startfile`, which is the shell's own protocol handler.

    No command line and no shell: the URI goes to the registered handler, so a
    query containing `&` or a quote cannot become a second command. Unexecuted on
    the build box; there is no Windows here.
    """

    def open_uri(self, uri: str) -> None:
        if sys.platform != "win32":
            raise OSError("opening a link needs Windows")
        os.startfile(uri)  # noqa: S606


# -- resolving a YouTube query to the video that plays -----------------------


@dataclass(frozen=True)
class Resolved:
    """A video that a query resolves to, and its title."""

    url: str
    title: str = ""


class TrackResolver(Protocol):
    def resolve(self, query: str) -> Resolved | None: ...


# A browser's user agent, because youtube.com answers a script with a page that
# carries no results at all.
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
# YouTube's own JSON is written without spaces, but a re-serialised copy may carry
# them, so the colon may be followed by whitespace.
_VIDEO_ID = re.compile(r'"videoId":\s*"([A-Za-z0-9_-]{11})"')
# A title is JSON, so a quote inside one is escaped: the capture has to allow
# `\"` rather than stop at it, or "Tum Hi Ho" loses everything after the quote.
_VIDEO_TITLE = re.compile(r'"title":\s*\{\s*"runs":\s*\[\s*\{\s*"text":\s*"((?:[^"\\]|\\.)*)"')


def first_video(page: str) -> Resolved | None:
    """The first result on a YouTube search page, or None when there is none.

    YouTube puts its results in the page's own JSON, so the first `videoId` is the
    top result. A consent wall, an error page or a blocked request carries none,
    and that is the case this returns None for rather than guessing.
    """
    found = _VIDEO_ID.search(page or "")
    if not found:
        return None
    title = ""
    named = _VIDEO_TITLE.search(page)
    if named:
        raw = named[1]
        try:
            title = str(json.loads('"%s"' % raw))
        except ValueError:
            title = raw
    return Resolved(WATCH_URL + found[1], title)


@dataclass
class YouTubeResolver:
    """The top result for a query, read from YouTube's own search page.

    Measured on the build box: 651 ms, 731 ms and 1484 ms for three queries, and
    the top video each time. It is one HTTPS GET with no key and no dependency,
    and it fails closed: no id in the page means no resolution, and the caller
    opens the search page instead of a video it made up.
    """

    timeout: float = 4.0

    def resolve(self, query: str) -> Resolved | None:
        import urllib.error
        import urllib.request

        url = search_url(YOUTUBE, query)
        request = urllib.request.Request(
            url, headers={"User-Agent": _UA, "Accept-Language": "en-US,en;q=0.9"}
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as reply:  # noqa: S310
                body = reply.read(2_000_000).decode("utf-8", "replace")
        except (urllib.error.URLError, OSError, ValueError):
            return None
        return first_video(body)


@dataclass
class NoResolver:
    """A resolver that never resolves: the search page is the whole path."""

    def resolve(self, query: str) -> Resolved | None:
        return None


# -- which app has the focus ------------------------------------------------


class Foreground(Protocol):
    def app(self) -> str: ...


@dataclass
class StaticForeground:
    name: str = ""

    def app(self) -> str:
        return self.name


@dataclass
class WindowsForeground:
    """The app with the keyboard focus, by process name, in about a millisecond.

    Used for one decision only: whether it is safe to press a player's confirm
    key. A keystroke goes to whatever has the focus, so the check comes before the
    press, not after. Unexecuted on the build box; there is no Windows here.
    """

    def app(self) -> str:
        if sys.platform != "win32":
            return ""
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        win_signatures.declare(user32, "user32")
        win_signatures.declare(kernel32, "kernel32")
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ""
        try:
            buffer = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                return ""
        finally:
            kernel32.CloseHandle(handle)
        return os.path.splitext(os.path.basename(buffer.value))[0]


def _same_app(reported: str, wanted: str) -> bool:
    """Is `reported` (a process name, an app id) the app `wanted`?"""
    return _fold(reported) == _fold(wanted) or _fold(reported).startswith(_fold(wanted))


# -- what it says when the fast path cannot finish the job ------------------

OPENED_SEARCH = {
    "en": "Opened {app} search for {query!r}. It is not playing yet.",
    "tenglish": "{app} lo {query!r} search open chesanu. Inka play avvatledu.",
    "te": "{app} లో {query!r} వెతికాను. ఇంకా ప్లే అవ్వట్లేదు.",
    "hi": "{app} में {query!r} खोज खोल दी। अभी चल नहीं रहा।",
}
OPENED_WATCH = {
    "en": "Opened YouTube: {title}. The player is loading; I could not confirm it started.",
    "tenglish": "YouTube lo {title} open chesanu. Player load avutundi; start ayyindo confirm cheyyaleka poyanu.",
    "te": "YouTube లో {title} తెరిచాను. ప్లేయర్ లోడ్ అవుతోంది; మొదలైందో నిర్ధారించలేకపోయాను.",
    "hi": "YouTube में {title} खोल दिया। प्लेयर लोड हो रहा है; शुरू हुआ या नहीं, पक्का नहीं कर सका।",
}
NO_FAST_PATH = {
    "en": "I have no fast path for {app}: that one needs the screen, so I am not starting it.",
    "tenglish": "{app} ki fast path ledu. Adi screen tho ne cheyyali, so nenu start cheyyatledu.",
    "te": "{app} కి ఫాస్ట్ పాత్ లేదు. అది స్క్రీన్ తోనే చేయాలి, అందుకే మొదలుపెట్టలేదు.",
    "hi": "{app} के लिए तेज़ रास्ता नहीं है। वह स्क्रीन से ही होगा, इसलिए शुरू नहीं कर रहा।",
}
CANNOT_OPEN = {
    "en": "I could not open {app}. Is it installed?",
    "tenglish": "{app} open cheyyaleka poyanu. Install ayyinda?",
    "te": "{app} తెరవలేకపోయాను. ఇన్‌స్టాల్ అయిందా?",
    "hi": "{app} नहीं खोल सका। क्या वह इंस्टॉल है?",
}


# ---------------------------------------------------------------------------
# The fixed set this is tested with: what he actually says
# ---------------------------------------------------------------------------

# One row per instruction: what is said, the action it must become, the app and the
# track. It is a fixed set on purpose - a percentage of an unstated set says
# nothing, and every row here is a sentence someone would really say to this
# product in Telugu, Tenglish, Hindi or English. `tests/test_media_fast_path.py`
# asserts every row, and `drishti media --selftest` runs the same rows on a
# machine with a player.
SPOKEN_SET: tuple[tuple[str, str, str, str], ...] = (
    # play a named song, the four ways he says it
    ("play kesariya on youtube", "play_track", "YouTube", "kesariya"),
    ("youtube lo kesariya play chey", "play_track", "YouTube", "kesariya"),
    ("యూట్యూబ్ లో కేసరియా ప్లే చెయ్", "play_track", "YouTube", "కేసరియా"),
    ("youtube par kesariya chalao", "play_track", "YouTube", "kesariya"),
    ("यूट्यूब पर केसरिया चलाओ", "play_track", "YouTube", "केसरिया"),
    ("youtube music lo lofi beats play chey", "play_track", "YouTube Music", "lofi beats"),
    # Spotify
    ("play arijit singh on spotify", "play_track", "Spotify", "arijit singh"),
    ("spotify lo arijit singh play chey", "play_track", "Spotify", "arijit singh"),
    ("spotify open chesi kesariya play chey", "play_track", "Spotify", "kesariya"),
    # pause and resume
    ("pause", "pause", "", ""),
    ("pause chey", "pause", "", ""),
    ("aagipo", "pause", "", ""),
    ("पॉज़ करो", "pause", "", ""),
    ("resume chey", "play", "", ""),
    ("play chey", "play", "", ""),
    ("चलाओ", "play", "", ""),
    # next and previous
    ("next song", "next", "", ""),
    ("next paata", "next", "", ""),
    ("తదుపరి పాట", "next", "", ""),
    ("अगला गाना", "next", "", ""),
    ("previous song", "previous", "", ""),
    ("mundu paata", "previous", "", ""),
    ("पिछला गाना", "previous", "", ""),
    # volume and mute
    ("volume up", "volume_up", "", ""),
    ("volume penchu", "volume_up", "", ""),
    ("శబ్దం పెంచు", "volume_up", "", ""),
    ("आवाज़ बढ़ाओ", "volume_up", "", ""),
    ("volume down", "volume_down", "", ""),
    ("sound taggu", "volume_down", "", ""),
    ("आवाज़ कम करो", "volume_down", "", ""),
    ("mute", "mute", "", ""),
    ("mute chey", "mute", "", ""),
    ("మ్యూట్ చెయ్", "mute", "", ""),
    ("म्यूट करो", "mute", "", ""),
    # stop, and asking what is playing
    ("stop the music", "stop", "", ""),
    ("paata aapu", "stop", "", ""),
    ("పాట ఆపు", "stop", "", ""),
    ("what is playing", "now", "", ""),
    # his shortest sentence, with no app named: it must not fall to the planner
    ("play kesariya", "play_track", "", "kesariya"),
    ("kesariya vey", "play_track", "", "kesariya"),
    ("tum hi ho esey", "play_track", "", "tum hi ho"),
    # a kind of music rather than a title
    ("play something telugu", "play_mood", "", "telugu"),
    ("telugu paata vey", "play_mood", "", "telugu"),
    ("konchem telugu paatalu vey", "play_mood", "", "telugu"),
    ("తెలుగు పాటలు వెయ్", "play_mood", "", "telugu"),
    ("play something hindi", "play_mood", "", "hindi"),
    ("hindi songs play chey", "play_mood", "", "hindi"),
    # a play with an app and no song: the player that is not playing becomes it
    ("spotify lo paata vey", "play", "Spotify", ""),
    ("youtube lo music play chey", "play", "YouTube", ""),
    # the everyday Tenglish ways of saying skip, back and volume
    ("paata maru", "next", "", ""),
    ("venakki paata", "previous", "", ""),
    ("konchem volume penchu", "volume_up", "", ""),
    ("volume konchem taggu", "volume_down", "", ""),
)
