<img src="assets/header.svg" alt="Drishti: a voice and screen agent for Windows, Telugu first. You talk, it looks, it does." width="100%">

![ci](https://img.shields.io/github/actions/workflow/status/Samrudh2006/drishti/ci.yml?label=ci)
![packaged client](https://img.shields.io/github/actions/workflow/status/Samrudh2006/drishti/client-exe.yml?label=packaged%20client)
![python](https://img.shields.io/badge/python-3.11%20%7C%203.12-3776ab)
![licence](https://img.shields.io/badge/licence-MIT-3da639)

Drishti is a desktop agent for Windows that you talk to. Hold **Ctrl+Alt+Space**, say what you want, and it works the window in front of you: it reads what is on screen, clicks a control by its name where the app exposes one, types, and takes several instructions in a row: one task runs at a time, the rest wait in the queue, and the steps of the task that is running are shown in the pill as it goes. Drishti is the Sanskrit word for sight.

It is built and tested, and it has not yet been driven by hand on a real desktop. Read the next section before you trust it with anything.

## Read this first

This is early, and the honest state matters more than the pitch.

- **Built and tested, not yet verified on a real desktop.** Every model call in the suite is a mock or a scripted plan, every screen is a frame built in code, every key press is a table lookup, and voice is audio buffers. Two tests do measure real programs: `tests/test_browser_cdp.py` launches a real headless Chromium and drives its own clicks and keystrokes through it, and `tests/test_focus_x11.py` does the same for X11 focus. Neither is a Windows desktop. Nobody has yet sat in front of a Windows laptop and used this.
- **Our own Windows client builds, starts, and opens a window on a real desktop. Typing into that window is not proven.** `drishti-client.exe` is built on a Windows runner, started with no Python installed, connected to a brain on loopback, and it completes a session and exits 0. The brain captures its own desktop now (`mss`, `src/drishti/capture/backends.py`), our engine drives one real task per scenario on a real Windows desktop in CI with a scripted planner standing in for a model, and through the packaged binary opening Notepad by name works: that run's log says `ok=True detail='sent open'`, and the capture below is that run. The step after it does not pass, and the reason is the confirmation gate rather than the client: the same run logged `ok=False detail='the focused element is unknown - you did not confirm it, so nothing was done'`, because no build approves a confirmation by itself and a runner has nobody to answer it. Still unproven: typing into a real window, a confirmation answered by a person, and a full hand-run on a real desktop.
- **Voice is wired, not proven.** The speech path is built and tested against buffers; it has not met a real microphone in this build.
- **You need a model.** The default is a hosted provider, `openrouter:google/gemini-3.1-flash-lite`, read from `OPENROUTER_API_KEY`. With no key, a task that needs a model fails with a sentence naming it. A local model is supported and is the setting to choose if nothing should leave the machine. Typing and the direct file tools need no key.

## What it does

You speak or type. It decides what the request means, splits it into the separate things you asked for, and runs them one at a time, keeping the rest queued.

While a task runs, a small pill sits at the bottom of the screen and shows the plan: which step is running, which are done, which are still pending, and what comes next. You can stop it, and the stop takes effect immediately for anything that has not been sent. A line already sent to the client has already happened and cannot be recalled.

Some requests are better done without touching the screen, so those go to direct tools instead: editing a file, creating one, having a model write an edit, and building a document. When one of those runs you are told what happened. If that message cannot be delivered, the task ends with an error saying what could not be delivered rather than quietly reporting success, because a task you were not told about is not finished.

There is one rule in that router worth knowing: a request that sounds like the name of a document builds a document, unless a window is in front of you or you named one, in which case it types into the window. The screen is evidence the words do not have.

## How it decides what to click

It picks a control by its name, not by a pixel. The client reads the window in front of you and sends the brain a table of the controls it found: an id, a role, the name, the value, whether it is enabled, and where it sits in the frame. The model is shown that table and answers `press #4`. An agent working from a picture clicks whatever is at a coordinate and nothing tells it what it hit; a named control either is in the table or it is not.

Before anything is posted, the command is checked against the screen it was written for. A command that names a control is re-read by the client at the moment it acts, so a control that moved between the frame and the click is still found. A command that aims at a point is checked against the newest frame, and the check is deliberately small: the pixels around the point, not the whole screen, because a clock ticking in a corner does not invalidate a click on a button. A display that changed size invalidates everything, because the whole screen moved. That is `is_stale()` in `src/drishti/engine/bridge.py`.

When the control is not there, the answer is a refusal and not a guess: `element 4 is not in the table this turn was shown`, sent back to the planner as a sentence it can work around. A control that is disabled is marked disabled in what the model is shown, with the hint that something has to happen first (`src/drishti/expert.py`). The rule the engine is built on is one line in `src/drishti/engine/flight.py`: never aim at something we could not find. The reader drops a control with no usable box, drops one whose centre is outside the frame, and sends nothing at all when it cannot read the window, rather than an empty table that would tell the model the screen has no controls (`src/drishti/client/ax.py`).

There is no accuracy score for this, and this file will not invent one. What the checks prove is the plumbing: that the reader returns a non-empty table, and that a click written in frame coordinates lands on the screen point that frame corresponds to. The second of those is the check that is red in CI today, so read the click path as designed and built, not yet proven on a real desktop.

## The seven states

The pill has one mark, not seven: a round lens with an iris ring, a dark pupil and a catchlight, drawn from the palette by `pill/mark.py`. Every state is that same eye in a different phase, and each phase is a function of the state the agent is actually in rather than a timer, so the mark can never suggest that something is happening when nothing is.

<img src="assets/states/seven-states.svg" alt="The eye in all seven states: hold, listen, confirm, say, plan, stopped, error" width="624">

| | State | The eye in that state | What it means |
|:--:|---|---|---|
| <img src="assets/states/state-hold.svg" width="44" alt="hold"> | **Hold** | Still, cream rim, dark pupil inside an iris ring. | Waiting on you. Nothing moves until you speak or type. |
| <img src="assets/states/state-listen.svg" width="44" alt="listen"> | **Listen** | Marigold rim, the lens opens wider, pupil drifting toward the cursor. | Hearing you. The microphone is open and the waveform beside it is real audio, not a decoration. |
| <img src="assets/states/state-confirm.svg" width="44" alt="confirm"> | **Confirm** | Cream rim, pupil sweeping a slow circle. | Asking you before it acts. It waits for your answer and does nothing until you give one. |
| <img src="assets/states/state-say.svg" width="44" alt="say"> | **Say** | The same sweeping eye as Confirm. | Speaking back to you. |
| <img src="assets/states/state-plan.svg" width="44" alt="plan"> | **Plan** | Cream rim, pupil centred, one blink when a step lands. | Working through the steps in the order they run, with the step in flight wearing the live marigold. |
| <img src="assets/states/state-stopped.svg" width="44" alt="stopped"> | **Stopped** | The same still eye as Hold. | You stopped it. Anything not yet sent never leaves. |
| <img src="assets/states/state-error.svg" width="44" alt="error"> | **Error** | Kumkum rim, pupil contracted. | Something failed, and it says what failed rather than going quiet. |

Seven states, five drawings: Hold and Stopped are the same still eye, and Confirm and Say are the same sweeping one. What separates each pair is what the pill says and does, not the mark, so a still image shows five marks and the pairs only separate in motion.

Every length in the mark is a fraction of the box it is drawn in, including the rim and the iris ring, so the lens keeps its rim, its ring and its catchlight at 18 px in a step row, at 96 and 192 px in the assets here, and at 280 px in the film's end card. A fixed two-pixel rim reads as a heavy outline at 30 px and disappears at 280, which is how an eye turns into a green disc.

The colours are the pill's own, from `docs/PILL.md` and `src/drishti/pill/theme.py`: cream `#FBF1DE` for the rim, the iris ring and the catchlight, leaf `#1E5B45` for the lens, ink `#151B2B` for the pupil, marigold `#E9A13B` for Listen, kumkum `#C2402E` for Error. `tests/test_pill_contrast.py` fails on any colour that is not in that palette.

<img src="assets/pill-panel.png" alt="The pill's plan panel at 2x: the eye in the header, a Stop control, and four step rows marked done, failed, running and pending" width="620">

The same code drawing rows rather than the header mark. Rendered by the pill's own drawing code (`draw.render_scaled` in `src/drishti/pill/draw.py`) from the same `PillModel` the tests build, at 2x, on a plain ground with nothing added: four step rows, done, failed, running and pending. A finished step is the thinking eye, the step in flight is the acting eye in the live marigold, a failed step is the error eye, and a step that has not run is the HOLD eye dimmed. Nothing in this image was drawn, mocked up or retouched by hand.

## What it looks like

<img src="assets/screenshot-windows.png" alt="The packaged client on a Windows runner: Notepad open on an empty document, with the run's log windows behind it" width="768">

The packaged client on a Windows runner, with Notepad opened by name. The editor is
empty: this run's typed line was refused by the safety gate because there was nobody
to confirm it. Opening a window on a real Windows desktop is what this proves; typing
into one is not yet proven here.

> capture: the brain photographs display ? with backend mss for run_task
> engine: sink returned for 'open "Notepad"': ok=True detail='sent open'

## Install

You need Windows and Python 3.11 or newer. If you do not have it, `install.bat` prints the command:

```
winget install -e --id Python.Python.3.12
```

Then:

```
install.bat
run.bat
```

`install.bat` creates a virtual environment, installs the package, installs the speech library, and installs our own Windows client, `drishti-client.exe`, checking it against the SHA-256 in `packaging/client.sha256` before it is used. If that file is missing it downloads nothing and prints where to get the client by hand. `run.bat` starts the brain on port 8765 and launches the client in dry run, which plans and shows you what it would do without doing it.

The client is ours. It is built by `.github/workflows/client-exe.yml` and published on this repository's releases page.

### Windows will warn you first

The installer is not code-signed, so Windows shows a warning before it runs. This is
what those screens say and what to press:

1. A dialog headed **Windows protected your PC** appears. Press **More info**, then
   **Run anyway**.
2. If Explorer blocks the downloaded file instead, right-click it, choose
   **Properties**, tick **Unblock** at the bottom of the General tab, then **OK**, and
   run it again.

Those two screens are the whole of it: nothing else is being asked of you, and nothing
is turned off by going through them.

## What it needs from you

- **A model.** Defaults to `openrouter:google/gemini-3.1-flash-lite`, read from `OPENROUTER_API_KEY`.
- **Chrome or Edge** if you want it to drive a browser.
- No Rust toolchain. The client comes prebuilt.

Keys live in the environment, never in a config file. To change the provider, put your own `%APPDATA%\drishti\config.toml` in place on Windows (`~/.config/drishti/config.toml` elsewhere) rather than editing anything in the tree.

## Where the code stands

Everything in this section is measured at `ea8d4b5`, the commit this file is written against, and each item names where the number comes from so it can be run again. Nothing here is carried over from an older commit.

- **How much of it is ours.** `scripts/engine_ratio.py` counts Python and Rust source in this tree, blank lines and whole-line comments excluded, and writes `docs/ENGINE-RATIO.md`. At `ea8d4b5`: 37,202 lines of ours in 182 files; 0 lines of vendored code that the product imports, because the last vendored module left the product in that commit; and 13,273 lines of upstream Rust clients in 59 files, kept as reference, because the client we ship is ours. Three numbers and no percentage: one figure would fold code we import and code we only read into the same word.
- **The gates.** `.github/workflows/ci.yml` runs `mypy --strict src/drishti`, the full test suite on Linux 3.11, Linux 3.12 and Windows, and `pytest --cov=drishti --cov-fail-under=80`. The badges at the top are live workflow badges, so they show the run at the commit you are reading rather than a count typed into this file. This file prints no pass count: it moves with every push, and a number written here is wrong the day after it is written.
- **The benchmark.** `scripts/benchmark_desktop.py` runs 20 fixed desktop tasks offline against a scripted provider and a bounded desktop substitute, on loopback, with no model. It scores the harness and the routing, not a model and not a Windows desktop, and no score is quoted here: the one this file could print would be a fact about the machine it ran on.

## What it does not do yet

- It has not been driven by hand on a real Windows machine. That is the next thing, and it is not a formality.
- The packaged client's desktop check is red past its first step. `.github/workflows/client-exe.yml` builds `drishti-client.exe`, starts it with no Python installed, connects it to a brain on loopback, and requires the session to confirm itself, and that passes. It then opens Notepad by name through the packaged binary, which works, and the run's log says so. Typing into the window does not happen: the safety gate refuses the line because a confirmation needs a person and a runner has nobody, and the click check does not pass either. Until those two are green, "the client can drive" is a claim about our code and not about the binary people download.
- A confirmation has not been answered by a person in this build. No build approves one by itself any more: a confirm request is answered with a person's answer or with a no. On a CI runner there is nobody, so the line is refused rather than clicked, which is the right behaviour and not the same thing as the path being proven.
- There is no installer of our own. `install.bat` and the published client are the install, and it is not code-signed.
- Voice has not met a microphone in this build.
- Telugu first is the aim, and the recogniser underneath it today is a hosted one, `openai:gpt-4o-mini-transcribe`, which has never been given Telugu here. What is written is the way to plug in your own model through the `command` backend without touching our code. A recogniser of our own that hears Telugu and Tenglish well is the part that is missing, and it will be judged on recorded sentences, not on one good run.
- The camera is never automatic. It turns on only when you ask, shows an indicator while it is on, and turns off with the task.

## Licence

MIT, Copyright (c) 2026 Samrudh Dwivedula.

Third-party code, its licences and the exact upstream commit are recorded in `docs/ATTRIBUTION.md`. Everything under `src/drishti` is ours.
