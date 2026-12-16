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
instruction and prints the key it would press without pressing anything;
`--keys` sends it, which is Windows-only.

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

## Never fake a match

For "play <track>", the router opens the app if one was named, uses its search
path, waits for the player to load, then asks the session reader again. If the
reader does not show the requested track, the answer is what is actually playing:

> I could not confirm 'kesariya'. What is playing is: Playing: Tum Hi Ho - Arijit Singh (Spotify).

A wrong "playing Kesariya" is worse than an honest "still playing Tum Hi Ho",
because the first one makes the user stop checking. This is the same rule as a
wrong transcript or a wrong dose: the wrong thing has to be visible before it
counts as done.

## What was measured here, and what was not

| Piece | How it is proven | Status |
|---|---|---|
| Understanding 26 media sentences in Telugu, Tenglish, Hindi and English | `evals/tenglish_questions.json` -> `tests/test_media.py` | passing |
| Not swallowing "open Spotify", "stop", "play a game" | `tests/test_media.py` | passing |
| Press arithmetic (toggle-aware) | `tests/test_media.py` | passing |
| Confirmation, including the unconfirmed path | `tests/test_media.py` with a scripted session reader | passing |
| The pill's now-playing line | `tests/test_media.py`, `tests/test_pill.py` | passing |
| SMTC JSON parsing, including broken replies | `tests/test_media.py` | passing |
| Sending real media keys (`WindowsTransport`) | needs Windows | **unexecuted** |
| Reading a real SMTC session (`WindowsSession`) | needs Windows | **unexecuted** |
| Opening a player and driving its own search | needs Windows and a player | **unexecuted** |

## The words it knows

| Job | English | Tenglish | Telugu | Hindi |
|---|---|---|---|---|
| pause | pause | pause chey | ఆపు | रोको |
| resume | play, resume | play chey | వాయించు | चलाओ |
| next | next song | next paata | తదుపరి పాట | अगला गाना |
| previous | previous song | mundu paata | మునుపటి పాట | पिछला गाना |
| stop | stop the music | paata aapu | పాట ఆపు | गाना बंद |
| volume up | volume up, louder | volume penchu | శబ్దం పెంచు | आवाज़ बढ़ाओ |
| volume down | volume down | volume taggu | శబ్దం తగ్గించు | आवाज़ कम |
| mute | mute | mute chey | మ్యూట్ | म्यूट करो |
| play a track | play kesariya on spotify | spotify lo kesariya play chey | - | - |
| what is playing | what is playing | emi paata vastundi | ఏమి పాట | क्या चल रहा |

A bare "stop", "play", "next" or "previous" is deliberately **not** a media
command: "stop" on its own means stop the agent, and "play" could be a game. Those
need a media word or an app name beside them.
