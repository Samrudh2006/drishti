# Drishti on Windows

A local screen-and-voice agent: you talk or type, it sees the screen and clicks,
types and navigates for you, and it builds files directly when the result is a
file rather than an app state.

Engine: freefall (MIT), vendored at `027b9aa6bb`, with its official Windows
client. Our layer sits on top: task splitter, file builder, speech backends,
free-model list, command line. Attribution in `NOTICE`.

## Install, once

1. `winget install -e --id Python.Python.3.12`
2. `winget install -e --id Ollama.Ollama`, then start Ollama once.
3. Double-click **install.bat**.

`install.bat` creates `.venv`, installs Drishti and the vendored engine, adds
multilingual speech support, downloads the official Windows client MSI
(`Freefall-windows-x64.msi`, v0.2.0), **checks its SHA-256 against the published
one before installing**, and runs `drishti doctor` at the end. No Rust toolchain
is needed.

## Run

- **run.bat** starts the brain on `ws://127.0.0.1:8765/v1/session` and then the
  screen client. The first run is `--mode dry-run`: it looks and plans, it does
  not click. When you trust it, run
  `freefall-windows --brain ws://127.0.0.1:8765/v1/session --mode background`.

## Do things without clicking

```
drishti make "make a presentation about Telugu speech models" --out .
drishti make "write a report about the launch" --format docx
drishti make "create a poster for the demo" --format png
drishti make "make a video about the build plan" --format mp4
drishti do "make a poster about the demo, then write a report about the launch"
```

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

Measured with `small`: English exact, Hindi correct in Devanagari, Tenglish
keeps the English words and the intent, Telugu alone fails. Your own models are
the answer for Telugu; that is what the `command` backend is for.

## If something is wrong

| Symptom | Fix |
|---|---|
| `drishti doctor` says engine missing | `pip install -e .` inside `.venv` |
| client not on PATH | re-run install.bat; it verifies the MSI hash |
| brain will not start | `python -m drishti serve --port 8765` in a terminal to see why |
| clicks the wrong thing | stay in `--mode dry-run` and read the plan first |
| Ollama unreachable | `ollama serve` |

## What is not done yet

Continuous capture (a frame ring with a change gate) is not in; the engine looks
on demand. Background input that does not steal focus and DXGI capture are the
next two lifts from the vendored engine's Windows client, which already has both
in Rust and needs wiring to our brain. The measurement harness for his hardware
is `scripts/bench_loop.py` in the previous build; the equivalent here is
`drishti doctor` plus per-step timings once the engine is wired.
