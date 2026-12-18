# Media: playing, pausing, and saying what is actually playing

Music is the job where the screen is the wrong route. A pause is not a click at
coordinates; it is the media key, which reaches whatever is playing with no window
focused and no screenshot taken. So the media layer has two halves and neither of
them looks at pixels:

- **transport** - the keys that change playback (play/pause, next, previous, stop,
  volume up, volume down, mute);
- **session reader** - what is playing, from the system media transport controls
  (SMTC), which names the track, the artist and the owning app.

`drishti media` prints the current line. `drishti media "pause chey"` parses the
instruction and prints what it would do without doing it; `--keys` runs it, which is
Windows-only. `drishti media --selftest` runs the fixed set of spoken commands (53
rows, `SPOKEN_SET` in `src/drishti/media.py`) and prints what each one becomes and
which path serves it; `--selftest --keys` runs the same rows for real and prints what
the session reader saw afterwards.

## The fast path: no window is found, clicked or scrolled

A media command is answered by a route that does not look at the screen. Which one
serves a command is decided before anything is done:

| what he says | route | cost (ms) | what happens |
|---|---|---|---|
| "pause chey", "next paata", "volume penchu", "mute" | `keys` | 40 (740 for play/pause, which must read the state first because the key toggles) | one `SendInput` media key; nothing has to be focused |
| "what is playing" | `read` | 700 | one read of the system media session |
| "youtube lo kesariya play chey", "play kesariya" | `resolved` | ~2100 typical, 4600 ceiling | YouTube's own search page is read over HTTPS, the top result's `watch?v=` URL is opened, and the player starts it |
| "play something telugu" | `resolved` | same | the mood becomes one search that returns a long playlist video, then the same watch URL |
| "youtube music lo ...", "spotify lo ..." | `search` / `spotify` | ~1200 typical | the player's own search deep link, then the session reader |
| "spotify lo paata vey" (an app, no song) | `resume` | ~2000 | the app's own entry point, then the play key, then the session reader |
| "vlc lo ..." | `planner` | - | no fast path for that player: the planner drives the screen, as before |

The YouTube search page was measured on the build box on 18 December 2026 over seven
queries - 614, 678, 701, 734, 792, 820 and 844 ms - with the right top result each
time, including a query typed in Telugu script. The SMTC read's cost is a PowerShell
start-up. The rest are the shape of the call they describe and are estimates until
`--selftest --keys` runs them on his laptop. The route table is in `route_for()`;
`tests/test_media_fast_path.py` asserts every row of the fixed set has one that is not
`planner`.

Four decisions in the fast path are worth stating:

- **A name is not a click.** Spotify's deep link `spotify:search:<q>` puts the query
  in the app; the app's own confirm key plays the top result. That key is pressed
  **only when Spotify owns the keyboard focus**, checked by process name, because a
  stray Enter lands in whatever does have it. `spotify:track:<id>` and
  `spotify:playlist:<id>` skip the search entirely when he names an id.
- **No app named is still a request.** "play kesariya" goes to the player that is
  already playing, or to YouTube, which needs nothing installed and starts from a
  watch URL. It used to fall through to a sentence about an unnamed player, which is
  how his shortest sentence did nothing at all.
- **A kind of music is not a title.** "play something telugu" and "telugu paata vey"
  become one search - `telugu hit songs jukebox` - because the top result for it is a
  30-song playlist rather than a single track. There is no title to match, so the
  confirmation is that playback started: a session that was not playing before, or a
  different track from the one that was.
- **No fast path is not a silent plan.** A player we cannot drive quickly is left to
  the planner exactly as before, and a request that cannot be served says so in one
  sentence rather than starting a plan that wanders.

## One player at a time

Opening a second player does not stop the first: Spotify keeps playing under a YouTube
tab and the user hears both. So a play that is about to start a different player
presses pause **first**, because the pause key reaches the session that is playing now
- after the new link opens, the same key would pause the thing that was just started.
The same browser counts as a different session too: a watch URL opens a new tab and
the video playing now keeps playing under it.

A play with an app named and no song - "spotify lo paata vey" - opens that app first
for the same reason. The play key reaches whatever is playing, so without opening it
the request would toggle YouTube instead of starting Spotify. When the session still
shows another app afterwards, the answer says so rather than claiming a resume.

## Why the media keys, and not a click

Measured earlier on this box: a synthetic mouse press moves the OS keyboard focus
to the window it lands on (window 10485762 -> 2097154 with `xdotool getwindowfocus`).
A pause that steals focus from what the user is typing in is a bad pause. The
media keys have no such side effect: they are a virtual key (0xB3 play/pause, 0xB0
next, 0xB1 previous, 0xB2 stop, 0xAF/0xAE/0xAD volume) delivered to the session
owner, not to whatever window happens to be frontmost.

## The key toggles, so look before pressing

Play/pause is one key that toggles. Pressing it while already playing pauses the
song, which is the opposite of what was asked. So the router reads the session
first and presses nothing when the state already matches:

| instruction | state | presses |
|---|---|---|
| play | playing | 0 |
| pause | playing | 1 |
| pause | paused | 0 |
| play | paused | 1 |
| next / previous / stop / volume / mute | any | 1 |

Two of those rows are not the whole answer:

- **Volume is a step, not a nudge.** One volume key press moves the system volume by
  2%, which is inaudible and reads as "it did not work". "louder" is five presses
  (about 10%) and "konchem penchu" - a little - is two. The size is in
  `presses_for()`, separate from `press_count()`, which only answers whether the key
  should be pressed at all.
- **A play with nothing playing is a refusal, not a tick.** The play key with no
  session does nothing at all, so the answer is "Nothing is playing, so there is
  nothing to resume. Name a song and I will start it" - never the idle line with a
  tick beside it.
- **Stop is verified.** The stop key is a request: several players treat it as pause
  and a few ignore it. After stop the router reads the session again, presses pause
  if it is still playing, and if it is *still* playing it says so with the track
  name. Reporting "stopped" off one key would be the same lie as claiming a track
  that never started.

## Never fake a match

For "play <track>", the router opens the app if one was named, uses its search
path, waits for the player to load, then asks the session reader again. If the
reader does not show the requested track, the answer is what is actually playing:

> I could not confirm 'kesariya'. What is playing is: Playing: Tum Hi Ho - Arijit Singh (Spotify).

A wrong "playing Kesariya" is worse than an honest "still playing Tum Hi Ho",
because the first one makes the user stop checking. This is the same rule as a
wrong transcript or a wrong dose: the wrong thing has to be visible before it
counts as done.

Two things count as confirmation, and the order matters:

- **The video we opened.** A resolved play knows the video's title, because YouTube's
  own page gave it to us, and the session reports the title of what is playing. So the
  two titles are compared. This needs no transliteration, which is the point: the words
  he said may be in Telugu or Hindi script and the title is in Latin, and a confirmation
  that depends on translating them can fail for a reason that has nothing to do with
  whether the song started. On a machine where the romaniser could not be imported, that
  is exactly what happened - the right video opened and the answer was "I could not tell
  if it started", which tells the user the product does not know whether it worked.
- **His words.** For a player with no title to compare - Spotify's search link names no
  track - the session's track is matched against what he said, and a query in either
  script is also compared as the Latin a person would type, through
  `drishti/voice/romanise.py`, with the transliterator alone as a fallback when that
  package cannot be imported. Without that, the right song would be reported as
  unconfirmed.

## What was measured here, and what was not

| Piece | How it is proven | Status |
|---|---|---|
| Understanding the media sentences in Telugu, Tenglish, Hindi and English | `evals/tenglish_questions.json` -> `tests/test_media.py` | passing |
| The eight daily requests end to end, in all four ways he says them | `tests/test_media_daily.py` | passing |
| Not swallowing "open Spotify", "stop", "go back", "play a game" | `tests/test_media.py`, `tests/test_media_daily.py` | passing |
| Press arithmetic (toggle-aware) and the volume step | `tests/test_media.py`, `tests/test_media_daily.py` | passing |
| Confirmation, including the unconfirmed path and a cross-script match | `tests/test_media.py`, `tests/test_media_daily.py` | passing |
| Switching players: the pause lands before the open | `tests/test_media_daily.py` (one ordered timeline) | passing |
| A mood, confirmed by playback rather than by title | `tests/test_media_daily.py` | passing |
| The pill's now-playing line | `tests/test_media.py`, `tests/test_pill.py` | passing |
| SMTC JSON parsing, including broken replies | `tests/test_media.py` | passing |
| Sending real media keys (`WindowsTransport`) | needs Windows | **unexecuted** |
| Reading a real SMTC session (`WindowsSession`) | needs Windows | **unexecuted** |
| The fixed set of 53 spoken commands, and the route and cost of each | `tests/test_media_fast_path.py`, `drishti media --selftest` | passing |
| The top result for a query, read from YouTube's search page | measured on the build box, 614-886 ms over seven queries | **measured here** |
| Opening a player, its confirm key, and pausing the other one | needs Windows and two real players | **unexecuted** |

## The words it knows

| Job | English | Tenglish | Telugu | Hindi |
|---|---|---|---|---|
| pause | pause | pause chey, aagipo | ఆపు | रोको |
| resume | play, resume | play chey | వాయించు | चलाओ |
| next | next song | next paata, paata maru | తదుపరి పాట | अगला गाना |
| previous | previous song | mundu paata, venakki paata | మునుపటి పాట | पिछला गाना |
| stop | stop the music | paata aapu | పాట ఆపు | गाना बंद |
| volume up | volume up, louder | volume penchu, konchem penchu | శబ్దం పెంచు | आवाज़ बढ़ाओ |
| volume down | volume down | volume taggu, konchem taggu | శబ్దం తగ్గించు | आवाज़ कम |
| mute | mute | mute chey | మ్యూట్ | म्यूट करो |
| play a track | play kesariya on spotify | spotify lo kesariya play chey, kesariya vey | - | - |
| a kind of music | play something telugu | telugu paata vey | తెలుగు పాటలు వెయ్ | - |
| play in an app | play on spotify | spotify lo paata vey | స్పాటిఫై లో పాట వెయ్ | - |
| what is playing | what is playing | emi paata vastundi | ఏమి పాట | क्या चल रहा |

A bare "stop", "play", "next", "previous" or "go back" is deliberately **not** a media
command: "stop" on its own means stop the agent, "play" could be a game, "go back" is
a browser. Those need a media word or an app name beside them.
