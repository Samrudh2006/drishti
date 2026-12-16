<p align="center">
  <img src="docs/images/drishti-mark.svg" alt="Drishti" width="110">
</p>

<h1 align="center">Drishti</h1>

<p align="center">A voice and screen agent for Windows, built Telugu-first.</p>

<p align="center">
  <b>it sees. it does.</b><br>
  చూస్తుంది. చేస్తుంది.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/status-pre--alpha-black.svg" alt="Status: pre-alpha">
  <img src="https://img.shields.io/badge/platform-Windows-black.svg" alt="Platform: Windows">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-black.svg" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/python-3.11%20%7C%203.12-black.svg" alt="Python 3.11 and 3.12">
</p>

You talk or type. It sees the screen, clicks, types and navigates. When the answer is a file rather than an app state, it builds the file instead of driving an app to make one.

**Status: the brain runs, the Windows application has not.** The [Status](#status) tables say what is proven, by which test, and on which machine. Nothing in this repository has run on a Windows machine yet. That is the one fact the rest of this README is organised around.

## <img src="docs/images/icons/list-check.svg" width="20" height="20"> Contents

- [What it does](#what-it-does)
- [See it run](#see-it-run)
- [Install](#install)
- [Run](#run)
- [What you can ask it](#what-you-can-ask-it)
- [Status](#status)
- [How it works](#how-it-works)
- [Models](#models)
- [Speech and Telugu](#speech-and-telugu)
- [Testing and CI](#testing-and-ci)
- [Credits](#credits)
- [Licence](#licence)
- [Roadmap](#roadmap)

## <img src="docs/images/icons/eye.svg" width="20" height="20"> What it does

<table>
<tr>
<td valign="top"><img src="docs/images/icons/stack.svg" width="20" height="20"> <b>Several instructions at once</b><br>One sentence becomes an ordered list of tasks. "Make a poster about the demo, then write a report about the launch" runs both, in order. A failed task does not drop the rest, and the summary says what failed and why.</td>
<td valign="top"><img src="docs/images/icons/file-plus.svg" width="20" height="20"> <b>Files, not mouse paths</b><br>docx, pptx, png, gif, mp4, md and csv are written directly by python-docx, python-pptx, Pillow and ffmpeg. No Office window opens and the pointer does not move.</td>
</tr>
<tr>
<td valign="top"><img src="docs/images/icons/wave.svg" width="20" height="20"> <b>Speech that can change language mid-sentence</b><br>Telugu, Hindi, English and Tenglish, decided per utterance rather than per session, with your own model pluggable behind one interface.</td>
<td valign="top"><img src="docs/images/icons/cpu.svg" width="20" height="20"> <b>Local first, and no paid path</b><br>The default model runs in Ollama. A free cloud tier is optional. A model ID that is not free is refused, and there is no paid fallback anywhere in the tree.</td>
</tr>
<tr>
<td valign="top"><img src="docs/images/icons/target.svg" width="20" height="20"> <b>Element names, not points</b><br>A target is resolved to a named control with a role and a rectangle, so a misheard word still lands on the right button. Pixels are the last resort, not the first.</td>
<td valign="top"><img src="docs/images/icons/eye.svg" width="20" height="20"> <b>A pill that shows what it heard</b><br>Before it acts, the floating window shows the transcript it is about to work from. A wrong transcript is visible before the click, not after it.</td>
</tr>
</table>

## <img src="docs/images/icons/terminal.svg" width="20" height="20"> See it run

Both recordings are real runs on Linux, made before any Windows build existed. Each frame carries its own label saying what it is and what it is not, and both captions below say what the recording proves and what it does not.

![One utterance, two instructions, run in order](docs/images/drishti-queue.gif)

Two instructions in one utterance, carried out in order. Task 1 becomes active and task 2 queues behind it, then both close and the summary counts what happened. **What this proves:** the splitter, the queue on the engine's own task store, and the session protocol, on a real terminal. **What it does not prove:** that the Windows application works. The frame says so: no model is loaded and the engine's demo provider drives the plan, so this is the brain, not the product.

![The browser resolver clicking and typing in real Chrome](docs/images/drishti-browser.gif)

The DOM over CDP resolver in a real Chrome. It reads the page into a numbered element list, clicks Search, then types into the field, and the pointer never moves from where it was. **What this proves:** element grounding in a browser, a click and a type that do not need the mouse, and that the keyboard goes back to the window that had it. The second window keeps focus and its caret, and the log prints the keyboard handoff on both sides. **What it does not prove:** anything about Windows, or about a page on the internet. The page is a local demo at `127.0.0.1:8765` and the frame says there is no network.

## <img src="docs/images/icons/download.svg" width="20" height="20"> Install

Two prerequisites, then one file.

```
winget install -e --id Python.Python.3.12
winget install -e --id Ollama.Ollama
```

Start Ollama once so the service exists. Then double-click `install.bat`. It creates `.venv`, installs Drishti and the vendored engine, adds faster-whisper, downloads the Windows client MSI at v0.2.0 and checks its SHA-256 against the published hash before installing it, and finishes by running `drishti doctor`. No Rust toolchain is needed on the machine.

`drishti doctor` is the first thing to read if something is missing. It checks Python, the engine, the client, ffmpeg, faster-whisper and the config directory, and prints the fix for each gap.

## <img src="docs/images/icons/play.svg" width="20" height="20"> Run

Double-click `run.bat`. It starts the brain on `ws://127.0.0.1:8765/v1/session` and then starts the screen client in dry-run: it looks, it plans, it does not click. Dry-run is the default everywhere.

When the plan looks right, let it act:

```
freefall-windows --brain ws://127.0.0.1:8765/v1/session --mode background
```

Guide mode explains and points, and the client refuses every acting command itself. Esc twice stops everything, in every mode.

![The brain running on Linux](docs/images/brain-run-linux.png)

The brain on Linux, before any Windows build: one utterance becomes two tasks and both run to done. This is the brain and its protocol, not the application. Screenshots of the application will go here when the Windows build has run on the laptop.

## <img src="docs/images/icons/file-plus.svg" width="20" height="20"> What you can ask it

Ask for a file:

```
drishti make "make a presentation about Telugu speech models" --out .
drishti make "write a report about the launch" --format docx
drishti make "create a poster for the demo" --format png
drishti make "make a video about the build plan" --format mp4
```

Ask for several things in one breath:

```
drishti do "make a poster about the demo, then write a report about the launch"
```

`drishti do` splits on "then", "after that", "also", semicolons, numbered lists, sentence boundaries, and "and" when the next fragment starts with an instruction. The tasks run in order.

Check the machine and see what is loaded:

| Command | What it does |
|---|---|
| `drishti doctor` | python, engine, client, ffmpeg, faster-whisper, config directory |
| `drishti free-models` | the OpenRouter models that are free and can see a screen, plus the config block |
| `drishti models` | the same list as JSON |
| `drishti skills` | the skills in `./skills`, or match one to a request |
| `drishti indicator` | walk the floating pill through its states |
| `drishti elements` | render the numbered element vocabulary from a dumped tree |
| `drishti capture-probe` | report which rung of the capture ladder works, optionally grabbing one frame |
| `drishti serve` | the brain on its own, when you want it in a terminal |

## <img src="docs/images/icons/check-circle.svg" width="20" height="20"> Status

Counted in the tree at `drishti-win-20261216-fc978db3`: 474 test functions across 40 files (502 tests collected, 497 passing and 5 skipped as Windows-only). The Linux CI job runs the suite on Python 3.11 and 3.12 with a coverage floor of 80, plus `ruff` and `mypy --strict` on our package. The Windows job runs the whole suite and then the tests that need a real desktop.

**Proven.** Implemented, and a test that runs on every push covers it.

| Capability | Test |
|---|---|
| Task splitter: one instruction becomes several, in order | `tests/test_tasks.py` |
| Queue in a session: the next task starts when the first closes | `tests/test_scheduler.py`, `tests/test_session_queue.py` |
| Session against the real brain over a loopback WebSocket | `tests/test_harness_protocol.py` |
| Continuous frames: ring buffer, changed frames, wait for a change | `tests/test_frame_stream.py` |
| Changed rectangle, and the rule for a small change | `tests/test_changed_rect.py` |
| File building: pptx, docx, xlsx, png, gif, md, csv, mp4 through ffmpeg | `tests/test_deliver.py` |
| Command line: `make`, `do`, `free-models`, `models`, `doctor`, `serve`, `skills`, `indicator`, `elements`, `capture-probe`, `live`, `first-run` | `tests/test_cli.py`, `tests/test_live_cli.py` |
| Speech backends behind one interface: whisper, sherpa, command | `tests/test_pluggable.py` |
| Streaming speech: voice activity detection, partials, finals | `tests/test_voice_stream.py` |
| Free-model list, with paid models refused | `tests/test_free_models.py` |
| Skills: folder format, loader, matcher, fixed steps | `tests/test_skills.py` |
| Record and replay: recording format, replay engine, asking at a gap | `tests/test_record.py` |
| Recorder: a session becomes a recording of named elements, resolved through the DOM or UIA at the moment of the click, with a point only as a flagged last resort | `tests/test_recorder.py` |
| Skills wired into `do`: a matching skill with a recording replays its steps, and the model is asked only at a gap | `tests/test_skillrun.py` |
| Browser resolver: a Chromium page read as the element vocabulary, clicked through the DOM by default so neither the pointer nor the keyboard focus moves, with synthetic mouse events only as a measured fallback | `tests/test_browser_cdp.py`, `tests/test_focus_x11.py` |
| Intent gate: instruction, question, aside or dictation decided before anything is queued, with an honest uncertain | `tests/test_intent.py`, and the eval set in `evals/tenglish_questions.json` |
| Capability routing: a document, deck, spreadsheet or code edit goes to the file builder, not to a browser | `tests/test_capability_routing.py` |
| Two lanes: audio and action on separate threads that never wait on each other | `tests/test_lanes.py` |
| The whole loop joined with every part injected: key, listening, partials, final, confirm, split, plan, run | `tests/test_live.py` |
| First run: every piece sorted into present, installable or manual, with the installer injected | `tests/test_firstrun.py` |
| Camera as an explicit frame source: off unless asked for, with a reason, shown in the pill while it is on, and closed when the task ends | `tests/test_vision.py` |
| App launcher: a name resolved against an index built from the machine, asking once when two apps match equally | `tests/test_launcher.py` |
| Pixel to absolute mapping, key combos, UTF-16 typing units | `tests/test_geometry.py` |
| Element vocabulary: roles, names, boxes, numbered for the model | `tests/test_structure_elements.py` |
| UI Automation reader, against fake controls | `tests/test_structure_uia.py` |
| Capture ladder: which rung to try, what to do when one fails | `tests/test_capture_ladder.py` |
| Capture probe, over injected DLLs | `tests/test_capture_probe.py` |
| The pill's state model: hold, listen, confirm, plan, stopped, error | `tests/test_pill.py` |
| Indicator state machine | `tests/test_indicator.py` |
| Phase timing | `tests/test_timing.py` |

**Written, and the first run is on Windows.** The code is in the tree. The test exists and is skipped off Windows, so no machine has exercised the real calls.

| Capability | Test | What is unproven |
|---|---|---|
| Windows capture: PrintWindow, BitBlt, DXGI | `tests/test_win_capture.py` | the real DLL calls, on real hardware |
| Our own client input: structs, DPI, SendInput, click and key sequences | `tests/test_windows_client.py` | that Windows accepts the structs we build |
| Overlay with capture exclusion and click-through | `tests/test_overlay.py` | that the window is invisible to our own capture and transparent to clicks |
| The pill as a window on screen | `tests/test_pill.py` covers the state model only | rendering, and the six phases on a real display |
| Changed rectangle sent by the Windows client | `patches/windows-changed-rect/` | it has not been compiled |
| Vendored client end to end: MSI install, handshake, capture, clicks | none | everything |
| The hold chord's keyboard hook | `tests/test_hotkey.py` covers the chord logic only | that Windows delivers the events, and that the hook never swallows a key |
| PyInstaller build and the frozen `drishti doctor` | `packaging/drishti.spec` | the build itself |

**Not written.** Named here so nobody goes looking.

- The app HTTP adapters, and the pixel fallback as a resolver of its own. The UIA resolver and the DOM over CDP resolver are written; the other two are design only, in `docs/STRUCTURE-AND-SKILLS.md`.
- The recorder's input hook on Windows. The resolution is written and tested; capturing the user's own events is not.
- Telugu speech recognition. See [Speech and Telugu](#speech-and-telugu).
- Our own client as the default. It is built piece by piece beside the vendored one, in the order set out in `docs/OWN-WINDOWS-CLIENT.md`.
- A signed installer, and any code signing.

## <img src="docs/images/icons/boxes.svg" width="20" height="20"> How it works

![Drishti: the parts, and which of them have run](docs/images/drishti-architecture.svg)

Every box in that diagram is a module in this tree or a named part of the design, and the border on each one carries the same three states as the tables above. The structure layer is tried in order: app HTTP, then DOM, then UIA, then pixels.

Five parts.

**The brain.** `drishti serve` runs the vendored engine's hub on `ws://127.0.0.1:8765/v1/session`. It holds the task store, plans each step and reads frames. Our code sits around it in `src/drishti`: the task splitter, the scheduler, the file builder, the speech backends, the free-model list, the changed-rectangle algorithm, the element vocabulary, the capture ladder, the browser resolver, the pill, the skills format, the recording model, the recorder, the intent gate, the two lanes and the command line. The engine is freefall, vendored at `027b9aa6bb363acadb06f3843113fe5f9ee093ae`, recorded in `PINNED.txt` and `NOTICE`.

**The client.** A Rust client on the same machine captures the screen, reads the accessibility tree and posts input. Today that is the vendored Windows client, installed from the MSI. Our own client is being built in `src/drishti/client` (DPI, overlay, input) and `src/drishti/capture`, with the order and the reasoning in `docs/OWN-WINDOWS-CLIENT.md`.

**The structure layer.** A target is a name, not a point. One interface, four resolvers, tried in order:

| Order | Resolver | What it gives | Fails when | State |
|---|---|---|---|---|
| 1 | App HTTP surface, opt-in adapter | the exact object, no screen at all | the app has no API | not written |
| 2 | DOM over CDP, for Chromium and Electron | selector, box, and a click that never moves the pointer or the keyboard focus | not a browser window | written, tested against real headless Chrome |
| 3 | UI Automation, for native windows | name, role, patterns, box | canvas apps that publish no tree | written, tested against fakes |
| 4 | Pixel point from the vision model | something, at least | always, eventually | proven |

A wrong transcript survives this way: "Save" heard badly still matches the Save button by name in the tree, while a point does not. A CDP click leaves the cursor alone and, because it goes through the DOM by default, leaves the keyboard focus where the user had it; synthetic mouse events are the fallback for a page that ignores the DOM path, and that fallback is the one that does move focus, which is why it is not the default. Both are measured under a virtual X server in `tests/test_focus_x11.py`.

**The pill.** A small floating window that shows what the assistant is doing, in six phases: hold to talk, listening, what it heard before it acts, the plan and the running step, stopped, and error. The confirm phase is the important one: a wrong transcript has to be visible before it acts, not after.

![The pill, drawn from its state model](docs/drishti-pill-design-preview.png)

Drawn from the state model by `src/drishti/pill/preview.py`. The window itself has not been rendered on a real display yet.

**Skills.** Fixed steps for jobs you do often, recorded once and replayed.

```
skills/save-a-file/
  SKILL.md      name, when-to-use phrases, human steps, guidance
  replay.json   the recorded steps: kind, selector, value, window
  run.py        optional scripts
```

Four ship in the tree: `daily-report`, `make-a-deck`, `read-a-form` and `read-a-label`. A step is deterministic when its selector resolves. The model is asked in exactly two places, when a value is missing and when the target cannot be found because the screen no longer matches the recording. That is what makes a skill reliable instead of a prompt.

The wire contract is `protocol/freefall-protocol.v1.json`: one WebSocket per session, one JSON envelope per text frame, media in binary frames with a 13-byte header. The brain listens on loopback only unless you opt into a remote brain.

## <img src="docs/images/icons/cpu.svg" width="20" height="20"> Models

Local first. `drishti serve` defaults to `ollama:qwen3-vl:8b`, so nothing leaves the machine and nothing is spent.

A free cloud tier is optional:

```
drishti free-models
```

That prints the OpenRouter models that are free and can see a screen, plus the block to paste into the config. Every ID ends in `:free` and was checked against `https://openrouter.ai/api/v1/models` on 16 December 2026 for zero prompt and completion price and image input. Paid IDs are refused. When a free tier rate-limits, the local model takes over.

What leaves the machine depends on one setting, the model:

| Where the model runs | What leaves the machine |
|---|---|
| Local, in Ollama (the default) | nothing |
| A free OpenRouter model | screen frames, voice audio, and the element text of the window it is acting on |
| Your own `command` backend | whatever your program does with the wav it is handed |

There is no other path out. Dry-run sends frames and plans nothing, guide mode refuses every acting command in the client itself.

Settings live in two places. Drishti keeps its own files, including `tasks.sqlite`, in `%APPDATA%\drishti`, or wherever `DRISHTI_HOME` points. The engine reads `~/.config/freefall/config.toml` and a `freefall.toml` in the working directory, and takes `FREEFALL_*` environment variables and command line flags over both.

## <img src="docs/images/icons/wave.svg" width="20" height="20"> Speech and Telugu

Two backends behind one interface, chosen by config rather than by code. `stt.backend` and `tts.backend` take `whisper` (faster-whisper, multilingual), `sherpa` (what the engine ships), or `command`, which is your own program.

```toml
[stt]
backend = "whisper"
model = "small"
language = ""        # empty means detect

[tts]
backend = "command"  # text on stdin, audio out
command = ["C:\\tools\\mytts.exe"]
```

The honest state of Telugu, as measured on the whisper backend with `small`: English comes out exact, Hindi comes out correct in Devanagari, Tenglish keeps the English words and the intent, and Telugu alone fails. A Telugu-first assistant that cannot hear Telugu is not finished, and this README will not call it finished.

The `command` backend is the way in. A wav path in and text out for speech to text, text on stdin for speech out, so your own Telugu model plugs in without touching our code. Streaming voice activity detection and partial transcripts are already in the tree (`src/drishti/voice/stream.py`), which is the half of the problem that does not depend on which recogniser you choose.

## <img src="docs/images/icons/beaker.svg" width="20" height="20"> Testing and CI

```
pytest -q                                   # the suite
ruff check src/drishti tests                # lint
mypy --strict src/drishti                   # types, our package only
pytest --cov=drishti --cov-fail-under=80    # coverage floor
```

Three jobs in `.github/workflows/ci.yml`:

- **linux**, on Python 3.11 and 3.12: `ruff`, `mypy --strict`, and `pytest` with the coverage floor at 80.
- **windows**, on `windows-latest`: the whole suite, then a second pass for the tests that need a real desktop.
- **package**, on `windows-latest` after the other two: builds the brain with PyInstaller, runs `dist/drishti/drishti.exe doctor`, and uploads the build.

Tests that need a real desktop are marked `skipif` on the platform, so they are collected everywhere and skipped where they cannot run. Two files are marked that way today.

## <img src="docs/images/icons/link.svg" width="20" height="20"> Credits

The code in `src/drishti` is ours. Where an idea came from another project it is credited here and in `NOTICE`.

- **freefall** (MIT): the vendored engine, and the idea of a task store with one active task and a queue behind it.
- **cua** (MIT): the PrintWindow, BitBlt and DXGI capture ladder, and a background and foreground delivery contract.
- **Windows-Use** (MIT): a control-type to UIA-pattern vocabulary with a cached tree.
- **wr-web/openskydive** (Apache-2.0): a low-level mouse hook that tells a real click from injected input.
- **EschatiaLabs/localdive** (Apache-2.0): choosing among a short list of labelled actions by reading first-token logprobs instead of generating a plan.
- **UI-TARS** (Apache-2.0): the normalised 0 to 1000 action schema, used as a reference point.

No GPL or AGPL code, tables or constants are used anywhere in this tree.

## <img src="docs/images/icons/doc.svg" width="20" height="20"> Licence

MIT. See `LICENSE`. The vendored engine keeps its own licence in `LICENSE-freefall`, and the upstream notices are in `NOTICE`.

## <img src="docs/images/icons/route.svg" width="20" height="20"> Roadmap

1. First run on the Windows laptop: `install.bat`, `run.bat` in dry-run, `drishti doctor`. This is the only step that proves the application, and it comes before anything else on this list.
2. Measure capture and encode on that hardware with `drishti capture-probe`, then choose the capture rung from the numbers rather than from the docstrings.
3. Send the changed rectangle from the client, so the brain can tell a blinking cursor from a dialog.
4. The app HTTP adapters, so a click can name an object in an app that publishes one.
5. The recorder's input hook on Windows: the resolution is written and tested, capturing the user's events is not.
6. A small library of skills for the jobs he actually repeats, recorded on his own machine once the input hook exists.
7. Our own client as the default, after running it beside the vendored one on the same three tasks.
8. Telugu recognition through the `command` backend, then a streaming path that switches language per utterance.
