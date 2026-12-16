# Drishti

A voice and screen agent for Windows. You talk or type. It sees the screen, clicks, types and navigates, and when the result is a file rather than an app state, it builds the file directly.

![Drishti](docs/images/drishti-banner-1600x900.png)

Drishti is an open-source alternative to OpenAI's Skydive, built Telugu-first. Speech covers Telugu, Hindi, English and Tenglish and the language is detected per utterance, so it can change between sentences. The brain runs on your own machine and talks to a screen client over a loopback WebSocket. Local models are the default. A free cloud tier is optional, and there is no paid fallback anywhere in the tree.

Nothing in this repository has run on a Windows machine yet. The table below says which pieces are proven, and where.

## Status

Working means the capability is implemented and the test in the evidence column covers it, and the Linux job runs that test on every push. Written but unexecuted on Windows means the code is in the tree and has never run on a Windows machine. Planned means designed and not written.

| Capability | State | Evidence |
|---|---|---|
| Task splitter: one instruction becomes several, in order | working | `tests/test_tasks.py` |
| Queue in a session: the next task starts when the first closes | working | `tests/test_scheduler.py`, `tests/test_session_queue.py` |
| Session against the real brain over a loopback WebSocket | working | `tests/test_harness_protocol.py` |
| Continuous frames: ring buffer, changed frames, wait for a change | working | `tests/test_frame_stream.py` |
| Changed rectangle, and the rule for a small change | working | `tests/test_changed_rect.py` |
| Capture ladder: PrintWindow, BitBlt, DXGI, mss, in that order, demoting on error or a dead frame and re-probing after good frames | working | `tests/test_capture_ladder.py` |
| Capture rungs: the ctypes call sequence and the DIB plumbing, against fake DLLs | working | `tests/test_win_capture.py`, `drishti capture-probe` |
| The three Windows capture calls on a live desktop | written but unexecuted on Windows | `tests/test_win_capture.py`, marked `windows`; the CI windows job is their first real run |
| File building: pptx, docx, png, gif, md, txt, csv; mp4 through ffmpeg | working | `tests/test_deliver.py` |
| Command line: `make`, `do`, `free-models`, `models`, `doctor`, `serve`, `skills`, `indicator`, `elements`, `capture-probe` | working | `tests/test_cli.py` |
| Speech backends behind one interface: whisper, sherpa, command | working | `tests/test_pluggable.py` |
| Streaming speech: voice activity with an adaptive noise floor, pre-roll, hangover, partial and final transcripts | working | `tests/test_voice_stream.py`, on synthesised audio |
| Free-model list, with paid models refused | working | `tests/test_free_models.py` |
| Skills: folder format, loader, matcher, fixed steps | working | `tests/test_skills.py` |
| Record and replay: recording format, replay engine, asking at a gap | working | `tests/test_record.py` |
| Pixel to absolute mapping, key combos, UTF-16 typing units | working | `tests/test_geometry.py` |
| Indicator state machine | working | `tests/test_indicator.py` |
| Phase timing | working | `tests/test_timing.py` |
| Own client input: structs, DPI, SendInput, click and key sequences | written but unexecuted on Windows | `tests/test_windows_client.py` |
| Overlay with capture exclusion and click-through | written but unexecuted on Windows | `tests/test_overlay.py` |
| Indicator window on screen | written but unexecuted on Windows | `tests/test_indicator.py` covers the headless path only |
| Changed rectangle sent by the Windows client | written but unexecuted on Windows | `patches/windows-changed-rect/`, not compiled |
| Vendored Windows client end to end: MSI install, handshake, capture, clicks | written but unexecuted on Windows | none |
| PyInstaller build and the frozen `drishti doctor` | written but unexecuted on Windows | `packaging/drishti.spec` |
| Element vocabulary: a numbered tree the model acts on by index, action syntax, and a refusal for a stale or mismatched element | working | `tests/test_structure_elements.py`, `tests/test_structure_cli.py` |
| UIA reader: walk order, caps, role mapping, value reading, JSON dump | working | `tests/test_structure_uia.py`, against fake controls |
| A real UI Automation read of a live window | written but unexecuted on Windows | none; needs a Windows desktop |
| Structure layer: app HTTP surface, DOM over CDP, pixel fallback | planned | none |
| Recorder: input hook plus selector resolution | planned | none |
| A real microphone and a real speech model behind the streaming path | written but unexecuted | none; the detector and the plumbing are tested on synthetic audio |
| Telugu speech recognition | planned | none |

The recorder, the selectors and replay against a live window have never run. The streaming path is tested on synthesised audio with an injected transcription function; a real microphone and a real model behind it are the only unproven part. The three Windows capture calls have never run on a live desktop either: the rungs are exercised here against fake DLLs, and the windows CI job is the first real run. Telugu on its own is not recognised by the whisper backend as shipped: with `small`, English comes out exact, Hindi comes out correct in Devanagari, Tenglish keeps the English words and the intent, and Telugu alone fails. Your own model behind the `command` backend is the answer for Telugu.

## Install

You need Python 3.11 or newer and Ollama.

```
winget install -e --id Python.Python.3.12
winget install -e --id Ollama.Ollama
```

Start Ollama once, then double-click **install.bat**. It creates `.venv`, installs Drishti and the vendored engine, adds faster-whisper, downloads the official Windows client `Freefall-windows-x64.msi` at v0.2.0, checks its SHA-256 against the published one before installing, and runs `drishti doctor` at the end. No Rust toolchain is needed on the machine. Install notes, the run modes and a troubleshooting table are in `WINDOWS.md`.

## Quick start

Double-click **run.bat**. It starts the brain on `ws://127.0.0.1:8765/v1/session` and then starts the screen client in dry-run: it looks and plans, it does not click. When the plan looks right, let it act:

```
freefall-windows --brain ws://127.0.0.1:8765/v1/session --mode background
```

Ask for a file instead of a click:

```
drishti make "make a presentation about Telugu speech models" --out .
drishti make "write a report about the launch" --format docx
drishti make "create a poster for the demo" --format png
drishti make "make a video about the build plan" --format mp4
```

Give it several instructions in one breath:

```
drishti do "make a poster about the demo, then write a report about the launch"
```

`drishti do` splits on "then", "after that", "also", semicolons, numbered lists, sentence boundaries, and "and" when the next fragment starts with an instruction. The tasks run in order. A failed task does not drop the rest, and the summary says what failed and why.

Check the machine, and see what is loaded:

```
drishti doctor          # python, engine, client, ffmpeg, faster-whisper, config dir
drishti skills          # the skills in ./skills, or match one: drishti skills "make a deck"
drishti free-models     # the free models that can see a screen, and the config block
drishti indicator       # walk the floating indicator through its states
drishti capture-probe   # which capture rungs exist here, and grab one frame
drishti elements --dump tree.json   # read the live Windows UI tree into a file
drishti elements --from-json tree.json   # the numbered vocabulary the model acts on
drishti serve           # the brain on its own, when you want it in a terminal
```

![The brain running on Linux](docs/images/brain-run-linux.png)

The brain on Linux, before any Windows build: one utterance becomes two tasks, both run to done. This is the brain and its protocol, not the application. Screenshots of the application will be added once the Windows build has run.

## Architecture

Four parts.

**The brain.** `python -m drishti serve` runs the vendored engine's hub on `ws://127.0.0.1:8765/v1/session`. It holds the task store, plans each step, and reads frames. Our code sits around it in `src/drishti`: the task splitter, the file builder, the speech backends, the free-model list, the changed-rectangle algorithm, the skills format, the recording model, the indicator, and the command line. The engine is freefall, vendored at `027b9aa6bb` and recorded in `PINNED.txt` and `NOTICE`.

**The client.** A Rust client on the same machine captures the screen, reads the accessibility tree and posts input. The Windows client is the vendored one, installed from the signed MSI. Our own client is being built piece by piece in `src/drishti/client/` (DPI, overlay, input), with the plan and its order in `docs/OWN-WINDOWS-CLIENT.md`.

**The structure layer.** A target is a name, not a point. One interface, four resolvers, tried in order:

| Order | Resolver | What it gives | Fails when |
|---|---|---|---|
| 1 | App HTTP surface, opt-in adapter | the exact object, no screen at all | the app has no API |
| 2 | DOM over CDP, for Chromium browsers and Electron apps | selector, box, and a click that never moves the pointer | not a browser window |
| 3 | UIA, for native windows | name, role, patterns, box | canvas apps that publish no tree |
| 4 | Pixel point from the vision model | something, at least | always, eventually |

A wrong transcript survives this way: "Save" typed badly still matches the Save button by name in the tree, while a point does not. CDP clicks also leave the cursor alone, so structure and background input come in one step. The UIA half exists: the vocabulary, the action syntax and the reader that walks a Windows tree, tested against fake controls, with a real read of a live window still unexecuted. The app HTTP surface, DOM over CDP and the pixel fallback are not written yet. The design is in `docs/STRUCTURE-AND-SKILLS.md`.

**Skills.** Fixed steps for jobs you do often, recorded once and replayed.

The wire contract is `protocol/freefall-protocol.v1.json`: one WebSocket per session, one JSON envelope per text frame, media in binary frames with a 13-byte header. Dry-run is the default mode. Guide mode explains and points and the client refuses every acting command itself. Esc twice stops everything. The brain listens on loopback only unless you opt into a remote brain.

## Skills, record and replay

A skill is a folder:

```
skills/save-a-file/
  SKILL.md      name, when-to-use phrases, human steps, guidance
  replay.json   the recorded steps: kind, selector, value, window
  run.py        optional scripts
```

`SKILL.md` carries front matter with `name`, `when` and `steps`, then prose for a person. `replay.json` is the exact half. Two skills ship in `skills/`: `daily-report` and `make-a-deck`.

Record mode: you do the job once with the app watching. The recorder captures the input events and, for each one, resolves what was under the pointer through the structure layer, so a recorded step names an element rather than a point. Typed values are kept with the step.

Replay mode: steps run in order. A step is deterministic when its selector resolves. The model is asked in exactly two places, when a value is missing and when the target cannot be found because the screen no longer matches the recording. That is what makes a skill reliable instead of a prompt.

## Models and configuration

Local first. `drishti serve` defaults to `ollama:qwen3-vl:8b`, so nothing leaves the machine and nothing is spent.

A free cloud tier is optional:

```
drishti free-models
```

That prints the OpenRouter models that are free and can see a screen, plus the block to paste into the config. Every ID ends in `:free` and was checked against `https://openrouter.ai/api/v1/models` on 16 December 2026 for zero prompt and completion price and image input. Paid IDs are refused. When a free tier rate-limits, the local model takes over. There is no paid fallback in the code.

Settings live in two places. Drishti keeps its own files, including `tasks.sqlite`, in `%APPDATA%\drishti`, or wherever `DRISHTI_HOME` points. The engine reads `~/.config/freefall/config.toml` and a `freefall.toml` in the working directory, and takes `FREEFALL_*` environment variables and command line flags over both.

Speech is two backends behind one interface, chosen by config rather than by code. `stt.backend` and `tts.backend` take `whisper` (faster-whisper, multilingual), `sherpa` (what the engine ships), or `command`, which is your own program:

```toml
[stt]
backend = "whisper"
model = "small"
language = ""        # empty means detect

[tts]
backend = "command"  # text on stdin, audio out
command = ["C:\\tools\\mytts.exe"]
```

The `command` backend is how your own Telugu models plug in: a wav path in and text out for speech to text, text on stdin for speech out.

## Testing and CI

```
pytest -q                                   # the suite
ruff check src/drishti tests                # lint
mypy --strict src/drishti                   # types, our package only
pytest --cov=drishti --cov-fail-under=80    # coverage floor
```

Three jobs in `.github/workflows/ci.yml`:

- **linux**, on Python 3.11 and 3.12: ruff, `mypy --strict src/drishti`, and pytest with the coverage floor at 80.
- **windows**, on `windows-latest`: the whole suite, then a second pass for the tests that need a real desktop. Those are skipped off Windows.
- **package**, on `windows-latest` after the other two: builds the brain with PyInstaller from `packaging/drishti.spec`, runs `dist/drishti/drishti.exe doctor`, and uploads the build.

The tests that need a real desktop are marked `skipif` on the platform, so they are collected on every machine and skipped off Windows.

## Credits

The code in `src/drishti` is ours. Where an idea came from another project it is credited here and in `NOTICE`.

- **freefall** (MIT): the vendored engine, and the idea of a task store with one active task and a queue behind it.
- **cua** (MIT): excluding an overlay from capture, and a background and foreground delivery contract.
- **Windows-Use** (MIT): a control-type to UIA-pattern vocabulary with a cached tree.
- **wr-web/openskydive** (Apache-2.0): a low-level mouse hook that tells a real click from injected input.
- **EschatiaLabs/localdive** (Apache-2.0): choosing among a short list of labelled actions by reading first-token logprobs instead of generating a plan.
- **UI-TARS** (Apache-2.0): the normalised 0 to 1000 action schema, used as a reference point.

No GPL or AGPL code, tables or constants are used anywhere in this tree.

## Licence

MIT. See `LICENSE`. The vendored engine keeps its own licence file in `LICENSE-freefall`, and the upstream notices are in `NOTICE`.

## Roadmap

1. First run on the Windows laptop: `install.bat`, `run.bat` in dry-run, `drishti doctor`. This is the only step that proves the application.
2. Capture: measure capture and encode on real hardware with `python -m freefall bench capture`, then choose the capture path from those numbers.
3. Send the changed rectangle from the client, so the brain can tell a blinking cursor from a dialog.
4. Structure layer: the first real UIA read on Windows, then DOM over CDP, then the app HTTP adapters.
5. Recorder: the input hook plus selector resolution, so a recording names elements.
6. Skills wired into `do`: match, replay, and ask the model only at a gap.
7. Our own client as the default, after running it beside the vendored one on the same three tasks.
8. Streaming speech recognition, and your own Telugu models behind the `command` backend.
