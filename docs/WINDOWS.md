# Drishti on Windows

A local screen-and-voice agent: you talk or type, it sees the screen and clicks,
types and navigates for you, and it builds files directly when the result is a
file rather than an app state.

Engine: the upstream project this began as (MIT), pinned at `027b9aa6bb`. Its
Python brain was renamed into `src/drishti` and is being rewritten there module by
module; the client is ours, built from `src/drishti/client`. Our layer on top: task
splitter, file builder, speech backends, free-model list, command line. Attribution
in `docs/ATTRIBUTION.md`.

## Install, once

The shortest path is one line in PowerShell. It reads the newest release, downloads the
installer with the `.sha256` published beside it, refuses the download unless the two
digests agree, and runs it silently for this account:

```powershell
irm https://raw.githubusercontent.com/Samrudh2006/drishti/main/scripts/install/install.ps1 | iex
```

`docs/INSTALL.md` is that page: what the script does, the sentence it says when the digest
does not match, and where winget stands. What follows is the source install, which is the
path to take if you are changing the code.

1. `winget install -e --id Python.Python.3.12`
2. `winget install -e --id Ollama.Ollama`, then start Ollama once.
3. Double-click **install.bat**.

`install.bat` creates `.venv` in the checkout, installs the package from it, adds the
`faster-whisper` speech support, then reads the newest release's asset list, takes the
`*-setup.exe` name from it and downloads that file with the `.sha256` published beside it.
It **checks the download against that hash and keeps nothing that does not match**, runs the
installer silently for this account, and ends by checking whether Ollama is answering. No
Rust toolchain is needed, and no tag is written into the script, so a new release needs no
edit here. The release publishes an installer rather than a zip: v0.1.9 carries
`Drishti-0.1.9-setup.exe` and its `.sha256`, and nothing else.

The installer is unsigned, so Windows may show a SmartScreen warning; `install.bat` checks
the download against the release's published SHA-256, so only that exact build is installed.

**The zip is not the download.** `windows-zip.yml` builds a portable folder on dispatch and
keeps it as an artifact; it publishes nothing, and no release since v0.1.3 has carried a
zip. It installs the package with `.[local-stt]` and not the `voice` extra, so the brain it
carries has no `sounddevice`: that build opens, takes clicks and cannot hear, which is why
the installer installs `.[local-stt,voice]`. A person who wants the portable copy anyway
unzips it and runs `drishti-client.exe` from the folder, and should expect the microphone to
be missing.

## The first run

The first launch of the installed client opens one page, once. It shows the
hotkey, says whether a model is reachable and names both free ways when none is,
offers the phone pairing, and carries a box for a first task, so the first thing
the product does is something the person asked for. The page is served on this PC
only, at a random loopback address, and the marker that stops it coming back is
written when its Done is pressed or when a first task finishes.

It appears in the program a person installed. A source checkout, a test and a
check are the same command, and none of them opens a browser or writes into a
profile: `--setup` shows the page from a checkout on purpose.

## Run

- **run.bat** starts the brain on `ws://127.0.0.1:8765/v1/session` and then the
  screen client. The first run is `--mode dry-run`: it looks and plans, it does
  not click. When you trust it, run
  `drishti-client --url ws://127.0.0.1:8765/v1/session --mode background`.

## Do things without clicking

```
drishti make "make a presentation about Telugu speech models" --out .
drishti make "write a report about the launch" --format docx
drishti make "create a poster for the demo" --format png
drishti make "generate an image of a donkey" --format image   # needs image_route, see below
drishti make "make a video about the build plan" --format mp4
drishti do "make a poster about the demo, then write a report about the launch"
```

A poster is this build laying the words of the request out on a card, and it is what
`--format png` writes. A picture is not: nothing here can draw a donkey, so
`--format image` (or "generate an image of ...", "make me a picture of ...") sends the
words to an image service, and the reply is decoded and measured before anything is
saved. `image_route` in the config is that address, and it is empty by default, so a
picture request is one sentence saying no service is set - never a poster under a
`.png` name.

Two free routes are known, and neither is the default:

- `image_route = "https://stablehorde.net"` - Stable Horde, open source, the public
  anonymous key, no account and no card, and no mark on the picture. It is a queue:
  the job is posted and collected, and an anonymous request measured on 2026-12-19 sat
  at queue position ~900 with a 30-minute estimate. The sentence that comes back says
  how long it waited.
- `image_route = "https://image.pollinations.ai/prompt/{prompt}?width={width}&height={height}"`
  - one GET, a picture in seconds, one picture every 45 seconds per network, and a
  `pollinations.ai` mark stamped in the bottom-right corner that its `nologo` parameter
  does not remove. Measured, not assumed.

Whichever is set, the sentence that comes back says which address drew the picture and
`drishti disclosure` lists it with every other service that receives something you
typed, because the words leave this machine to be drawn.

`drishti do` splits one instruction into several and carries them out in order:
"then", "after that", "also", semicolons, numbered lists, sentence boundaries,
and "and" when the next fragment starts with an instruction. A failed task does
not drop the rest; the summary says what failed and why.

## Models

Local first, and free only:

```
drishti free-models      # the OpenRouter free models that can see a screen
```

Every ID in that list ends in `:free` and was checked against
`https://openrouter.ai/api/v1/models` for zero prompt and completion price and
image input. There is no paid fallback anywhere: when the free tier rate-limits,
the local model takes over. OpenRouter is off until you put a key in the config
(`%APPDATA%\drishti`); nothing spends without it.

## Speech

Telugu, Hindi, English and Tenglish, detected per utterance, so the language can
change between sentences. `drishti` ships `whisper` (faster-whisper) and
`command` (your own model) behind one interface:

```toml
[stt]
backend = "whisper"
model = "small"
language = ""        # empty = detect

[tts]
backend = "command"  # your own program: text on stdin, audio out
command = ["C:\\tools\\mytts.exe"]
```

On `small`, measured: English 0.0678 word error rate over 30 FLEURS sentences,
and Telugu fails outright - it answers in Arabic and Devanagari script. Seen by
hand, not measured: Tenglish keeps the English words and the intent. It is
measured now on CoSTA, and the paragraph below has the numbers and the
conditions behind them. So Telugu does not go to `small`: the Swanada tier
(`src/drishti/voice/`, MIT, its weights fetched on first use) takes it, and it
is on by default, and so does Hindi. Measured on one CPU core: 30 FLEURS Telugu sentences gave word error rate 0.102
in Telugu script at RTF 0.08, against 0.87 and 0.96 at RTF 7-8 for
whisper-small on the two it finished; 30 Hindi sentences gave 0.0693 for the
Indic model against 0.3755 for whisper-small on the same 30, which answered
some of them in Korean and Tamil script. Telugu speech has been measured on three kinds of audio. On read 16 kHz
sentences from FLEURS, 30 clips, the shipped on-device model gives 11.39% word
error rate and CER 0.0663, from the committed wrapper `evals/stt/swanada.py`:
onnx-asr NeMo preprocessor at 80 mel bins, preemphasis 0.97, per-feature
normalisation, greedy argmax over the model's own logits, blank index 0, one
thread, onnxruntime 1.23.2, on the 30 clips pinned by SHA-256 in
`evals/stt/manifest.json`. On spontaneous 8 kHz telephone-band conversation
from the open CoSTA Telugu-English set, 405 clips and 1.77 hours, the same
model gives 42.68% script-normalised, after English spellings are
transliterated into the script the model writes, and 55.05% if English words
are scored as written in the reference. Both are corpus-level: one aggregation
over the same 405 clips and 27,923 reference words, scored two ways, so what
differs is the scoring, not the statistic. On the clips in that set with almost
no English the script-normalised figure is 32.10%. The difference between
11.39% and 32% is the condition, not the model: 8 kHz telephone audio and
spontaneous speech are a harder test than read sentences, and the 11.39% figure
should never be quoted without that sentence next to it. Commands are a fourth
condition and are not measured yet; a 120-clip Tenglish command set is being
recorded for that rung. `evals/stt/RESULTS.md` has the per-clip table. English
stays on whisper, where it measured 0.0678 over 30 sentences, the best of the
three at the same sample size.
`DRISHTI_STT_CHAIN=0` turns the routing off
and builds one backend, which is what a machine without the extra wants. The
weights are 186 MB per language and are fetched separately, on the first
utterance in that language. The packaged brain is built on Python 3.13 with the
`local-stt` extra, so the same commands work inside the exe:
`drishti speech-model install swanada:te` fetches and hash-checks the Telugu
model, and `drishti speech-model status` lists every model with `ready` or
`missing`. Romanised Telugu has no measurement yet: no open
corpus of it with transcripts was found, so nothing here claims it.

## The floating indicator

`drishti indicator` shows the strip and walks it through its states, so you can
see it before you trust it. In a session the brain drives it from its own label:
Listening, Working, Paused. Borderless, always on top, top centre.

## If something is wrong

| Symptom | Fix |
|---|---|
| `drishti doctor` says engine missing | `pip install -e .` inside `.venv` |
| client not on PATH | re-run install.bat; it checks the download against `packaging\client.sha256` |
| brain will not start | `python -m drishti serve --port 8765` in a terminal to see why |
| clicks the wrong thing | stay in `--mode dry-run` and read the plan first |
| Ollama unreachable | `ollama serve` |

## What is proven, and where

Proven on Linux with no screen and no Windows: the brain's protocol, the task
queue and the splitter, driven by `src/drishti/harness.py`, a client that speaks
`protocol/drishti-protocol.v1.json` over loopback. One utterance - "show me a dry run, then
show me another dry run" - produced task #1 active, task #2 queued, then #1
done, #2 active, #2 done. `python -m pytest tests/test_harness_protocol.py`.

Not yet proven on a laptop with a person at the keyboard. The indicator window has
run on a real Windows desktop and been captured there: the `pill-clock` job opens
the real pill and checks the clock in three directions: a running task's timer must
repaint it, two captures a second apart must then differ, freezing the clock must
freeze the picture (so the difference cannot be something else on the desktop), and
a still state must paint nothing at all. On the same kind of runner's desktop, `windows-engine` sends the runner's own
screen as frames, and `ours-through-the-client` drives the packaged client through
our engine, failing unless it types and clicks where the frame said. A runner's
desktop is a runner's desktop, which is why `run.bat` starts in `--mode dry-run`
and `drishti doctor` reports each piece separately.

## How it watches the screen

Continuously, not one screenshot per step. The client streams frames; the brain
keeps the newest ones in a ring (`capture/ring.py`), marks a frame changed when
its bytes differ from the previous one, waits for a changed frame after each
action (`wait_change_after`), and re-plans when the screen changes under it.
Measured here: 0.002 ms per frame through the ring at 1920x1080, 32 KB a frame,
which is not where any latency comes from - capture and encode in the client are.

## What is not done yet

1. The Windows client does not yet send a change rectangle (`changed_rect` is
   null in the core session), so the brain compares whole frames byte for byte.
   That works; it just cannot tell "a cursor blinked" from "a dialog opened".
2. Background input and DXGI capture are in the Rust client and unverified from
   our side: no command from this brain has reached that client on Windows.
3. The measurement that matters is the engine's own: `python -m drishti bench
   capture` and `bench live`, run on his machine. Nothing here quotes a number
   from a README.
