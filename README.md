# Drishti

A desktop agent for Windows that you talk to. Hold **Ctrl+Alt+Space**, say what you want, and it works the window in front of you: it reads the screen as a list of named controls, clicks or types the one you named, and takes several instructions in a row. Drishti is the Sanskrit word for sight.

![ci](https://img.shields.io/github/actions/workflow/status/Samrudh2006/drishti/ci.yml?label=ci)
![packaged client](https://img.shields.io/github/actions/workflow/status/Samrudh2006/drishti/client-exe.yml?label=packaged%20client)
![python](https://img.shields.io/badge/python-3.11%20%7C%203.12-3776ab)
![licence](https://img.shields.io/badge/licence-MIT-3da639)

<img src="assets/screenshot-windows.png" alt="The packaged client on a Windows Server 2025 CI runner: Notepad in front holding the typed line, the runner's console with the run log behind it, and the Windows taskbar along the bottom" width="820">

The packaged client on a Windows runner. Notepad, opened by name, holds the line the run typed into it, `drishti click checkdrishti click check`, with the status bar reading Ln 1, Col 39. The console behind it is the runner's own log.

What this run did: `drishti-client.exe` opened a session against Notepad, the brain captured its own desktop, the engine planned three steps and the client carried all three out, the click landed at the point the frame maps to, and the client exited 0. What it is not: a laptop (it is a CI runner desktop, taskbar and `Test Mode` watermark included, and nothing here is cropped out), and a demonstration of the confirmation path, because there is nobody on a runner to answer a confirmation, so that path is not shown.

**Download the preview.** [Drishti-0.1.4-setup.exe](https://github.com/Samrudh2006/drishti/releases/download/v0.1.4/Drishti-0.1.4-setup.exe), 86,199,224 bytes. The link starts the download. From a terminal, the same file:

```
curl.exe -L -o Drishti-0.1.4-setup.exe https://github.com/Samrudh2006/drishti/releases/download/v0.1.4/Drishti-0.1.4-setup.exe
```

`curl.exe`, not `curl`: PowerShell aliases `curl` to `Invoke-WebRequest`, which does not take those flags. Then check what you downloaded before you run it:

SHA-256 `0f537861e77f7d3d8b4d54509ea8dc9d4463758869de226d641fbfe7e8a7b514`

It is unsigned, so Windows will warn you the first time you run it. It is a preview build, not a finished release.

When the brain is not there, the client says one sentence and exits with a status a script can read. The sentence names the address and says to start the brain with `drishti serve`; there is no traceback in it, and a windowed build shows it in a message box because there is no console. Pass `--log FILE` and it goes to the file instead.

The first run that opens a session says once, in one line, that it is planned: it plans and does not act, and the line names what would let it act. It is said once per install, not once per launch.

| Status | What happened |
| --- | --- |
| 0 | the session ran and the last task finished |
| 1 | anything the cases below do not cover |
| 3 | the deadline passed with a command still in flight |
| 4 | nothing is listening at the address |
| 5 | the brain opened the connection and never created a session |
| 6 | the brain closed the session with the task unfinished |

## Read this first

This is early, and the honest state matters more than the pitch.

- **Built and tested, and one real desktop run, not a hand run.** Every model call in the suite is a mock or a scripted plan, every screen is a frame built in code, every key press is a table lookup, and voice is audio buffers. Two tests do measure real programs: `tests/test_browser_cdp.py` launches a real headless Chromium and drives its own clicks and keystrokes through it, and `tests/test_focus_x11.py` does the same for X11 focus. Neither is a Windows desktop. The one Windows desktop that has run this is a CI runner, driven by a scripted planner, and that is the capture above. Nobody has yet sat in front of a Windows laptop and used it.
- **A confirmation has not been answered by a person.** No build approves one by itself: a confirm request is answered with a person's answer or with a no, and a runner has nobody, so the line is refused rather than clicked. That is the right behaviour and it is not the same thing as the path being proven.
- **Voice is wired, not proven.** The speech path is built and tested against buffers; it has not met a real microphone in this build.
- **Practice needs nothing, and is the fastest way to see it work.** `drishti-client.exe --practice` opens a canvas inside our own page: hold the three keys, say what you want, watch it press the control you named. No model, no key, no network, no permission, and nothing on your desktop is touched. It ends by naming where the key goes. What it measured and what it deliberately does not do: [docs/PRACTICE.md](docs/PRACTICE.md).
- **You need a model.** The default is a hosted provider, `openrouter:google/gemini-3.1-flash-lite`, read from `OPENROUTER_API_KEY`. With no key, a task that needs a model fails with a sentence naming it. A local model is supported and is the setting to choose if nothing should leave the machine. Typing and the direct file tools need no key.

## What it does

You speak or type. It decides what the request means, splits it into the separate things you asked for, and runs them one at a time, keeping the rest queued.

Each line is routed before it is planned. `route()` in `src/drishti/deliver.py` answers one of three: `artifact` builds the file, `media` sends a playback key, `screen` works the window in front of you. A noun that names a document with a making verb builds the document; the same noun without one, or with a screen hint in it, goes to the screen. The screen is evidence the words do not have.

While a task runs, a small panel sits at the top of the screen and shows the plan: which step is running, which are done, which are still pending. In the loop a person runs, `drishti talk`, the pill is fed from the session's own state (`src/drishti/live.py`) and painted by `src/drishti/pill/win.py`. The `serve` path that `run.bat` starts has no pill yet: `src/drishti/pill/feed.py` turns a posted line and its acknowledgement into a step, and the session does not call it.

For phone access away from home, see [Phone access with Cloudflare Tunnel](docs/PHONE-TUNNEL.md). It is off by default.

A stop ends the run at the next step. What has already happened stays happened, and `drishti undo` is the honest part of that: it takes back the last line the agent typed, or the last few, one backspace per character with the field read before the first press and after every one, and it says plainly when a line cannot be taken back - a click, a key press, a drag, a scroll and an open each name the reason instead of pretending. Every reversal is written into the same action journal as its own line, so the log holds what was done and what was taken back. That journal is `journal.jsonl` in the app's runs folder, kept for every session, and `drishti undo --dry-run` prints what it would take back without touching anything. The other half of a stop is the handoff: a run that stopped part-way keeps what it was doing, so "continue" picks it up from the screen as it is now, never repeating a line that already worked, and says what changed while he had the machine. `drishti handoff` shows what is waiting; `drishti watch "download complete"` is the same idea for the screen, a condition rather than a clock. Both are in `docs/WATCH-AND-HANDOFF.md`.

## The mark

The mark is his eye. Seven drawings, one per state, drawn by him and used exactly as drawn: the pill opens the file and places it, and nothing in the code reshapes, recolours or redraws any of them.

<img src="assets/brand/drishti-tile.png" alt="His tile: the eye on its white ground, the image the pill's header shows" width="96">

That is the tile the pill's header shows, at 36 px. A step row shows the drawing for that row's state, sized on the drawing rather than on the square file it sits in: the file is 506 px square with the eye in a 460 px band, so a 26 px square box drew the eye 24 by 13, and the row's box is the eye's own 44 by 26, which draws it 44 by 24.

## The seven states

One drawing per state, seven in all, one file each. The strip is his seven files placed on the pill's ink ground, in the order `pill/model.py` lists the phases.

<img src="assets/states/seven-states.png" alt="The seven state drawings on ink: hold, listen, confirm, say, plan, stopped, error" width="660">

| | State | The drawing | What it means |
|:--:|---|---|---|
| <img src="assets/states/state-hold.png" width="44" alt="hold"> | **Hold** | the eye at rest, pupil centred | Waiting on you. Nothing moves until you speak or type. |
| <img src="assets/states/state-listen.png" width="44" alt="listen"> | **Listen** | a marigold ring around the iris | Hearing you. The microphone is open and the waveform beside it is real audio, not a decoration. |
| <img src="assets/states/state-confirm.png" width="44" alt="confirm"> | **Confirm** | the lid lowered, the iris turned to you | Asking you before it acts. It waits for your answer and does nothing until you give one. |
| <img src="assets/states/state-say.png" width="44" alt="say"> | **Say** | the lid half down, the iris brighter | Speaking back to you: a refusal, or a question in your own language. |
| <img src="assets/states/state-plan.png" width="44" alt="plan"> | **Plan** | an arc above the lid | Working through the steps in the order they run, with the step in flight in the live marigold. |
| <img src="assets/states/state-stopped.png" width="44" alt="stopped"> | **Stopped** | two bars in the pupil | You stopped it. Anything not yet sent never leaves. |
| <img src="assets/states/state-error.png" width="44" alt="error"> | **Error** | a red-rust rim and a broken arc | Something failed, and it says what failed rather than going quiet. |

Every one of them is a still picture. The pill places the drawing and does not animate it: what moves in the panel is the clock in the Now card and the waveform beside the microphone, which are the pill's own drawing code and are not part of the icon set.

The pill's own colours, from `src/drishti/pill/palette.py`, are for the panel around the drawings: cream `#FBF1DE` for text, ink `#151B2B` for the ground, marigold `#E9A13B` for the live waveform and the running step's countdown, kumkum `#C2402E` for a stopped run. His drawings carry their own colours, and nothing in the code touches them.

## The pill panel

<img src="assets/pill-panel.png" alt="The pill's plan panel at 2x in two states: in flight, with two steps done, one running and one pending, and a step refused, with the refused step's reason on its own line" width="620">

The same code drawing a plan, at 2x, by `render_scaled()` in `src/drishti/pill/draw.py`, from the `PillModel` the tests also build. Top: a plan in flight, two steps acknowledged with their durations, the third running with its countdown, the fourth not started. Bottom: the same plan with the third step refused, so the header reads `Stopped:` in kumkum, the row turns kumkum, and the client's own reason sits on its own line under it. A finished step shows his confirm drawing, the step in flight his plan drawing, a failed step his error drawing, and a step that has not run his hold drawing dimmed. Nothing in the panel was drawn, mocked up or retouched by hand; the timings are the fields the model carries, filled by the script, not a measured run, and the text is DejaVu Sans because the render host has no Segoe UI.

## How a line reaches the screen

<img src="assets/architecture.svg" alt="Drishti end to end: heard, routed, decided, acted, shown, with the module behind each step and how far it is proved" width="100%">

Five columns, one instruction: heard, routed, decided, acted, shown. Every name in it is a file in this tree, and `scripts/architecture_svg.py` checks the tree before it draws a row, so a row whose module is gone drops to "not written" rather than describing a file nobody has. The solid arrow out is a command, the dashed arrow back is the client's acknowledgement, which is what ticks a step in the pill.

Two things in that picture are worth saying in words, because they are the part a reader usually gets wrong:

- **The engine that runs a session by default is ours.** `src/drishti/engine/select.py` is the switch: `resolve()` answers ours for an empty setting, for `ours` and for `default`, and the vendored loop only for the two values a config saved before the rename can still hold (`vendored`, and the upstream project's name, which the switch keeps reading on purpose). The loop is `src/drishti/engine/loop.py`, with `engine/sink.py` and `engine/bridge.py` posting the lines and `engine/session.py` giving it the session's hooks; it is the loop the Windows runner drives. The vendored loop in `src/drishti/server/dispatch.py` still runs when a checkout asks for it by name, and a packaged build ignores the variable and always runs ours. The default moved in `afa4b34` on 2026-12-17, after our engine had driven the packaged client on a real Windows desktop twice with the done check live. A name the switch cannot read runs the default, not the old loop; only a module that cannot be imported falls back to the vendored loop, and `drishti status` then says so in `engine fallback`.
- **The client is what carries a line out.** It acknowledges every line and answers every confirmation; a task whose lines are never acknowledged is a task that never finishes.

## How it decides what to click

It picks a control by its name, not by a pixel. The client reads the window in front of you and sends the brain a table of the controls it found: an id, a role, the name, the value, whether it is enabled, and where it sits in the frame (`src/drishti/client/ax.py`, `src/drishti/structure/elements.py`). The model is shown that table and answers `press #4`. An agent working from a picture clicks whatever is at a coordinate and nothing tells it what it hit; a named control either is in the table or it is not.

Before anything is posted, our engine checks the command against the screen it was written for (`is_stale()` in `src/drishti/engine/bridge.py`). A command that names a control is re-read by the client at the moment it acts, so a control that moved between the frame and the click is still found. A command that aims at a point is checked against the newest frame, and the check is deliberately small: the pixels around the point, not the whole screen, because a clock ticking in a corner does not invalidate a click on a button. A display that changed size invalidates everything, because the whole screen moved.

When the control is not there, the answer is a refusal and not a guess: `element 4 is not in the table this turn was shown`, sent back to the planner as a sentence it can work around. A disabled control is marked disabled in what the model is shown, with the hint that something has to happen first (`src/drishti/expert.py`). The rule the engine is built on is one line in `src/drishti/engine/flight.py`: never aim at something we could not find.

There is no accuracy score for this, and this file will not invent one. What the checks prove is the plumbing: that the reader returns a non-empty table, and that a click written in frame coordinates lands on the screen point that frame corresponds to. The Windows runner above is that second check passing end to end for the first time. Read the click path as designed, built, and run once under a scripted planner, not as a proven agent.

## Skills, and what it learns

A skill is a folder with a `SKILL.md`: a name, the phrases that select it, and the steps to run. Nine of them ship in `skills/`, and a skill someone imports lands in the data folder and replaces the shipped one by name. When a request matches a skill, the planner is given its steps in order as the plan to follow - not a replay of recorded clicks, because replaying clicks under a request that only resembles the one they were recorded for is how a script types into the wrong window.

Every failed line is also written down: one entry per app, verb and error code, with a count and one line saying what to do instead. A line that fails and succeeds on the retry records that, because the retry is the only evidence about what actually fixes that code. The lessons file keeps the error code and never the client's sentence, since the sentence can carry what was typed. `drishti lessons` prints them, `drishti lessons --forget <app>` drops them, and the prompt says plainly that a lesson is never a reason to skip a confirmation.

The format, the storage, the error-code table and exactly what has been run are in [Skills, and what this machine learns](docs/SKILLS-AND-LEARNING.md).

## The site

<img src="assets/screenshot-site.png" alt="The Drishti site: nav with Compare, Limits, Install from source and GitHub, the hero reading It sees. It does. with the Telugu line under it, and on the right a laptop frame around a Windows desktop with the pill showing a plan" width="820">

[drishti-windows.pages.dev](https://drishti-windows.pages.dev/), captured in a browser. The nav, the hero in English and Telugu, the two buttons, the two check lines under them, and on the right the laptop frame the site uses for a Windows desktop with the pill running a plan; the site's own caption under that frame says the desktop is a Windows CI runner, not a mock-up. Along the bottom, the four claims the site leads with: Windows Native, Voice First, Named Controls, Speech.

## Install

`drishti-client.exe` is the client: it is the window, and it needs a brain to talk to. With nothing listening on loopback it now starts the brain that shipped in the same folder, waits for it to listen, and stops it on exit; `--no-spawn` turns that off, and a brain that is already running is used and never touched. That path is tested against a stand-in brain on Linux and has not yet run from a packaged Windows build. With no brain beside it, the client still exits 4 with `the brain did not answer ...`, so a lone exe says why instead of opening a window onto nothing.

The first run from a checkout is five steps, in this order:

1. Windows and Python 3.11 or newer. If you do not have it:

   ```
   winget install -e --id Python.Python.3.12
   ```

2. `install.bat`. It creates `.venv`, installs the package and the speech library, then downloads the newest release's `drishti-windows-x64.zip` and the published `.sha256` beside it, refuses the zip unless the two agree, and unpacks it. The client lands in `drishti-windows-x64\drishti-client.exe` with the brain it starts in the same folder. There is no tag written in the script, so a new release needs no edit here.

3. A model: `OPENROUTER_API_KEY` in the environment, or Ollama if nothing should leave the machine. With neither, typing and the file tools still work and a task that needs a model fails with a sentence naming what is missing.

4. `run.bat`. It starts the brain on port 8765 and launches the client in dry run.

5. To let it click instead of only pointing, start the client with `--mode background` rather than the default dry run.

Steps 1 to 4 are what makes a run happen; step 5 changes what the run does. The page's install section lists the same steps, with one more for asking for a document instead of a click.

The client is ours. It is built by `.github/workflows/client-exe.yml` and published on this repository's releases page.

### A model on your own machine

A local model is optional and off by default. `drishti local` measures the GPU and suggests a size class for it - 8B class at 8 GB of VRAM, 14B-30B quantized at 12 to 23 GB, 30B+ at 24 GB and up - and prints the exact command that gets one. It is a suggestion: `local_llm` and `local_tier` in your own config override it, and an empty `local_llm` means off. Nothing is downloaded for you and no language model is bundled in the exe. Two servers are spoken to, Ollama over its own API and llama.cpp's `llama-server` over a GGUF file you already have, and the hosted provider stays behind either of them: a local model that is not running, not pulled, or slow to its first token hands the turn to the hosted provider with one sentence saying why. `docs/LOCAL-MODELS.md` has the details.

### Windows will warn you first

The client is not code-signed, so Windows shows a warning the first time you run it. This is what those screens say and what to press:

1. A dialog headed **Windows protected your PC** appears. Press **More info**, then **Run anyway**.
2. If Explorer blocks the downloaded file instead, right-click it, choose **Properties**, tick **Unblock** at the bottom of the General tab, then **OK**, and run it again.

Those two screens are the whole of it: nothing else is being asked of you, and nothing is turned off by going through them.

## What it needs from you

- **A model.** Defaults to `openrouter:google/gemini-3.1-flash-lite`, read from `OPENROUTER_API_KEY`.
- **Chrome or Edge** if you want it to drive a browser.
- No Rust toolchain. The client comes prebuilt.

Keys live in the environment, never in a config file. To change the provider, put your own `%APPDATA%\drishti\config.toml` in place on Windows (`~/.config/drishti/config.toml` elsewhere) rather than editing anything in the tree.

## Where the code stands

Everything in this section is measured at `3ca80b4` on 2026-12-18, and each item names where the number comes from so it can be run again. The counts move with the tree, so re-run the script an item names in the tree you are reading rather than trusting the number here. The tag `v0.1.0` is `c655c0f`, where the first item's two counts read 37,206 and 13,273.

- **How much of it is ours.** `scripts/engine_ratio.py` counts Python and Rust source in this tree, blank lines and whole-line comments excluded, and prints them; run `python scripts/engine_ratio.py` to see the counts for the tree you are in. At `3ca80b4`: 53,635 lines of ours in 237 files; 0 lines under `src/vendored`, a directory that no longer exists - the last module left it in `ea8d4b5`, its code had already been renamed into `src/drishti`, and how much of that tree is still upstream's is recorded in `docs/ATTRIBUTION.md`; and 13,428 lines of Rust in 59 files under `clients/`, kept as reference, because the client we ship is ours - ten of those files carry our changes, listed in `docs/ATTRIBUTION.md`. Three numbers and no percentage: one figure would fold code we import and code we only read into the same word.
- **The gates.** `.github/workflows/ci.yml` runs `mypy --strict src/drishti`, the full test suite on Linux 3.11, Linux 3.12 and Windows, and `pytest --cov=drishti --cov-fail-under=80`. The badges at the top are live workflow badges, so they show the run at the commit you are reading rather than a count typed into this file. This file prints no pass count and no coverage figure: they move with every push, and a number written here is wrong the day after it is written.
- **The benchmark.** `scripts/benchmark_desktop.py` runs 20 fixed desktop tasks offline against a scripted provider and a bounded desktop substitute, on loopback, with no model. It scores the harness and the routing, not a model and not a Windows desktop, and no score is quoted here: the one this file could print would be a fact about the machine it ran on.
- **The measured numbers.** `docs/MEASURED.md` carries the four numbers this project has measured on a real Windows desktop: click latency, type latency, capture to plan, and by-name targeting accuracy, each with its sample size, the machine, and one sentence saying exactly what it spans. They are printed by `scripts/ci/measure_latency.py` in `.github/workflows/latency.yml` and copied from that run, and they are not repeated here for the same reason the pass count is not: a number typed into this file is wrong the day after. None of the four contains a model: the plans are scripted and the accuracy check needs none.

## What it does not do yet

- It has not been driven by hand on a real Windows machine. That is the next thing, and it is not a formality.
- A confirmation has not been answered by a person in this build. On a runner the line is refused rather than clicked.
- The pill is painted in `drishti talk`, which needs a Windows desktop and has not run on one. The pill's window itself has run there, in the `pill-clock` job (`docs/WINDOWS.md`); what has not is a session painting it. The `serve` path that `run.bat` starts has no pill: `pill/feed.py` is written and tested, and the session does not call it.
- The installer is not code-signed, so Windows warns on the first run. Otherwise it is ours and it works: `packaging/drishti-installer.iss` builds the setup exe (this release: `Drishti-0.1.4-setup.exe`), and `windows-installer.yml` installed, launched and uninstalled it on a runner at `e27b1e4`.
- Voice has not met a microphone in this build.
- Telugu first is the aim, and it now has a recogniser of its own: the on-device Swanada tier in `src/drishti/voice/` (MIT, 186 MB of weights per language, fetched on first use, no key) takes Telugu and Hindi by default. Telugu speech has been measured on three kinds of audio. On read 16 kHz sentences from FLEURS, 30 clips, the shipped on-device model gives 11.39% word error rate and CER 0.0663, from the committed wrapper `evals/stt/swanada.py`: onnx-asr NeMo preprocessor at 80 mel bins, preemphasis 0.97, per-feature normalisation, greedy argmax over the model's own logits, blank index 0, one thread, onnxruntime 1.23.2, on the 30 clips pinned by SHA-256 in `evals/stt/manifest.json`. On spontaneous 8 kHz telephone-band conversation from the open CoSTA Telugu-English set, 405 clips and 1.77 hours, the same model gives 42.68% script-normalised, after English spellings are transliterated into the script the model writes, and 55.05% if English words are scored as written in the reference. Both are corpus-level: one aggregation over the same 405 clips and 27,923 reference words, scored two ways, so what differs is the scoring, not the statistic. On the clips in that set with almost no English the script-normalised figure is 32.10%. The difference between 11.39% and 32% is the condition, not the model: 8 kHz telephone audio and spontaneous speech are a harder test than read sentences, and the 11.39% figure should never be quoted without that sentence next to it. Commands are a fourth condition and are not measured yet; a 120-clip Tenglish command set is being recorded for that rung. The whisper model it used to fall through to is not close on the same read sentences: 87% and 96% on the two clips it finished, in Arabic and Devanagari script. Measured on 30 Hindi sentences: 6.9%, against 37.6% for whisper on the same 30. English stays on whisper and measured 6.8% over its own 30, the best of the three at that sample size, which is why the word for it here is not "exact". The harness and per-clip table are in `evals/stt/`. This file used to say that no open Tenglish corpus existed and that a measurement was running with no number quoted. The corpus exists (CoSTA, IIT Bombay, COLING 2025, github.com/csalt-research/CoSTA), the measurement is above, and it is worse than the FLEURS number, so both are written down rather than only the better one. The hosted model is still the default for the downloaded exe, whose brain is Python 3.11 and cannot run the on-device extra.
- The on-device recogniser is in the published installer. v0.1.4's brain is Python 3.13 with the `local-stt` extra, and the release records the frozen exe hearing a Telugu clip at `b73ed6a`; v0.1.3's brain was Python 3.11 and sent speech to the hosted model. In a source install the `local-stt` extra builds it and `drishti speech-model` works:
- A noise can cut a reply short. The protocol carries one voice message, `voice_out`, from the brain to the client, with no stop and no flush, and the client has no speech of its own, so when a cough stops the voice the audio that arrived while it was stopped is dropped and those few words are not spoken again: they stay on screen as text. Words are different from a cough: real words stop the voice, cancel the model's turn where the provider allows it, and become the next instruction.
- The camera is never automatic. It turns on only when you ask, shows an indicator while it is on, and turns off with the task.

### Preview: adaptive screen brains (free paths only)

Run `DRISHTI_ENGINE=vendored python -m drishti serve --adaptive-brains` for a read-only hardware and Ollama inventory at startup. It prints RAM, verified free VRAM if available, the memory class, and the selected rungs. It does not install Ollama or pull models. The Windows desktop release still needs its real-machine quality gate; this is opt-in. Existing `serve` profiles are unchanged.

It needs the vendored screen loop, and says so rather than starting on a loop that cannot serve it: the adaptive roles answer through that loop's turn hook, which hands them the verified frame and accessibility table. The vendored loop does not use this engine's done check: the frame-change check that refuses a `done` with nothing behind it lives in our engine, and the vendored loop answers completion its own way, with a model verdict behind its own flag. That is one more reason this preview stays opt-in and off by default. On our own engine, which is the default, `--adaptive-brains` exits with one sentence naming that requirement. The label cache below ships with that planner and nowhere else, so the default engine's cost per turn is unchanged.

Groq is first; OpenRouter Free is second; if neither can answer, Drishti says it cannot safely continue. To enable Groq, set `GROQ_API_KEY` and add `--confirm-groq-free` **only if the key belongs to an organization currently on Free and you want captured screen or task data sent to Groq**. To enable OpenRouter, set `OPENROUTER_API_KEY` and add `--enable-openrouter-free`; this mode sends only `:free` requests, blocks nonzero price, and disallows provider fallback. When Groq's headroom is too low for the next frame, dispatch directly to OpenRouter Free without making a Groq call that is likely to fail. A quota rejection expires at the longer of `Retry-After` and the applicable reset, with no same-turn retry. If neither provider answers, the pill shows `Model busy` and says "The model is busy right now. Try again in a moment." once through the configured shipping TTS backend. Connect the established voice output with `--status-tts-command '["path-to-existing-tts"]'` (passes only the sentence on stdin). Until that voice is configured, the pill shows the same plain error without audio. There is no paid fallback.

The startup probe reports local candidates but Ollama is **not** an acting or planning fallback in this preview. The 1 vCPU/1.95 GiB reference runner's `qwen2.5:0.5b` was slow and wrong on its small router and planner cases. This is not a benchmark of all small models or of your own machine. No model is installed, loaded or pulled just to emit the inventory line.

The normal route is deterministic and invokes one model: a text planner when the accessibility table is enough, or a vision model returning its plan in the same request. The first answer token changes the pill without dispatching any action. A complete, checked response can propose one grounded next command through the existing gate. Adaptive preview deliberately refuses pixel clicks and unknown, disabled, or mismatched AX targets. It does not change the STT or TTS stack. Role logs record the answering model, rejected/failed rungs, and model response milestones, without prompts or keys in those log events. `input.audio.end` timestamps the server's push-to-talk release, so voice timing starts before transcription.

Vision is on demand. Accessibility controls win when they suffice. The per-task cache keys labels to frame size, capture region/display/window metadata, JPEG hash, and live accessibility IDs/names/state/rectangles, with a thumbnail comparison to ignore only small visual noise when accessibility geometry is unchanged. Without accessibility, the JPEG must match exactly. A fresh `look again`, `take another look`, `check the screen`, `refresh the view`, or `malli choodu` bypasses it. One validated `look` from the text planner can ask for a fresh image; it cannot send input. The accepted JSON may be bare or one complete isolated JSON fence, never prose around it. Resizing did not reduce the Groq token cost in the tested sizes, so this preview does not change capture resolution. Treat the Free vision path as roughly two back-to-back image turns per minute; use it selectively instead of streaming frames.

## Licence

MIT, Copyright (c) 2026 Samrudh Dwivedula. `LICENSE` carries that and nothing else, so it reads as plain MIT.

The upstream code this project is derived from is MIT too, and its notice has to travel with the code it covers, so it sits verbatim in `NOTICE` at the repository root. Third-party code, its licences and the exact upstream commit are recorded in `docs/ATTRIBUTION.md`, which also lists what in `src/drishti` came from upstream: which modules are derived from it, and which files are still unchanged from it. Everything not on that list is ours.
