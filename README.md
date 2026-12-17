<img src="assets/header.svg" alt="Drishti: a voice and screen agent for Windows, Telugu first. You talk, it looks, it does." width="100%">

![tests](https://img.shields.io/badge/tests-3562%20passed%20%C2%B7%2022%20skipped-2ea043)
![mypy strict](https://img.shields.io/badge/mypy%20strict-0%20errors%20%C2%B7%202.4.1-3b82f6)
![python](https://img.shields.io/badge/python-3.11%20%7C%203.12-3776ab)
![coverage](https://img.shields.io/badge/coverage-77.03%25%20%C2%B7%20floor%2080%25-d29922)
![licence](https://img.shields.io/badge/licence-MIT-3da639)
![ci](https://img.shields.io/github/actions/workflow/status/Samrudh2006/drishti/ci.yml?label=ci)

Drishti is a desktop agent for Windows that you talk to. Hold **Ctrl+Alt+Space**, say what you want, and it works the window in front of you: it reads what is on screen, clicks a control by its name where the app exposes one, types, and takes several instructions in a row: one task runs at a time, the rest wait in the queue, and the steps of the task that is running are shown in the pill as it goes. Drishti is the Sanskrit word for sight.

It is built and tested, and it has not yet been driven by hand on a real desktop. Read the next section before you trust it with anything.

## Read this first

This is early, and the honest state matters more than the pitch.

- **Built and tested, not yet verified on a real desktop.** Every model call in the suite is a mock or a scripted plan, every screen is a frame built in code, every key press is a table lookup, and voice is audio buffers. Two tests do measure real programs: `tests/test_browser_cdp.py` launches a real headless Chromium and drives its own clicks and keystrokes through it, and `tests/test_focus_x11.py` does the same for X11 focus. Neither is a Windows desktop. Nobody has yet sat in front of a Windows laptop and used this.
- **Our own Windows client builds, starts, and cannot see the screen yet.** `drishti-client.exe` is built on a Windows runner, started, connected to a brain on loopback, completes a session and exits 0, and that check is in CI and passes. But the client sends a frame only from a still picture handed to it with `--frames`: nothing in the client grabs the desktop, and the brain does not ask for one. On a real machine the exe opens and does nothing. That is the next job, and it is not a formality.
- **Voice is wired, not proven.** The speech path is built and tested against buffers; it has not met a real microphone in this build.
- **You need a model.** The default is a hosted provider, `openrouter:google/gemini-3.1-flash-lite`, read from `OPENROUTER_API_KEY`. With no key, a task that needs a model fails with a sentence naming it. A local model is supported and is the setting to choose if nothing should leave the machine. Typing and the direct file tools need no key.

## What it does

You speak or type. It decides what the request means, splits it into the separate things you asked for, and runs them one at a time, keeping the rest queued.

While a task runs, a small pill sits at the bottom of the screen and shows the plan: which step is running, which are done, which are still pending, and what comes next. You can stop it, and the stop takes effect immediately for anything that has not been sent. A line already sent to the client has already happened and cannot be recalled.

Some requests are better done without touching the screen, so those go to direct tools instead: editing a file, creating one, having a model write an edit, and building a document. When one of those runs you are told what happened. If that message cannot be delivered, the task ends with an error saying what could not be delivered rather than quietly reporting success, because a task you were not told about is not finished.

There is one rule in that router worth knowing: a request that sounds like the name of a document builds a document, unless a window is in front of you or you named one, in which case it types into the window. The screen is evidence the words do not have.

## The seven states

Every state the pill can be in has its own mark. One stroke, one dot, no fills, no gradients: the mark is drawn on the same 24 px grid at every size, so it reads the same at 26 px in a task row and at 200 px on a page.

<img src="assets/states/seven-states.svg" alt="The seven Drishti state marks: hold, listen, confirm, say, plan, stopped, error" width="640">

| | State | What it means |
|:--:|---|---|
| <img src="assets/states/state-hold.svg" width="44" alt="hold"> | **Hold** | Waiting on you. Nothing moves until you speak or type. |
| <img src="assets/states/state-listen.svg" width="44" alt="listen"> | **Listen** | Hearing you. The microphone is open and the waveform is real audio, not a decoration. |
| <img src="assets/states/state-confirm.svg" width="44" alt="confirm"> | **Confirm** | Asking you before it acts. The marigold dot is the answer it is waiting for. |
| <img src="assets/states/state-say.svg" width="44" alt="say"> | **Say** | Speaking back to you. |
| <img src="assets/states/state-plan.svg" width="44" alt="plan"> | **Plan** | Working out what to do next, with the steps laid out in the order they will run. |
| <img src="assets/states/state-stopped.svg" width="44" alt="stopped"> | **Stopped** | You stopped it. Anything not yet sent never leaves. |
| <img src="assets/states/state-error.svg" width="44" alt="error"> | **Error** | Something failed, and it says what failed rather than going quiet. |

The colours are the product's own, from the pill palette: cream `#FBF1DE` for the mark, marigold `#E9A13B` for the one thing that needs you, on ink `#151B2B`. Nothing in these marks is picked by eye.

The pill draws these seven marks from `src/drishti/pill/mark.py`, one geometry per state on the 24 unit grid, scaled so the stroke holds: 48 px beside the prompt and 18 px in a task row. The marks do not animate and are not tinted by state, because kumkum on ink is under the 3:1 graphic floor. The SVG set in `assets/states/` is the same seven marks for the page.

## What it looks like

There is no screenshot in this file yet, and there will not be a drawing standing in for one. The only honest picture of this product is a capture of the real client running on a Windows desktop, and the packaged client cannot capture the screen yet. When that capture exists it lands here as `assets/screenshot-windows.png`; until then the file is not in the tree.

<!-- Slot for the real capture. When assets/screenshot-windows.png exists, replace the paragraph above with:
![Drishti running on Windows](assets/screenshot-windows.png)
-->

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

`install.bat` creates a virtual environment, installs the package, installs the speech library, and fetches a pinned Windows client after checking its SHA-256. `run.bat` starts the brain on port 8765 and launches the client in dry run, which plans and shows you what it would do without doing it.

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

The client we build ourselves is `drishti-client.exe`, produced by `.github/workflows/client-exe.yml`. When there is a published release it will be the thing to download; until then it is built and self-tested in CI and the installer keeps using the pinned binary.

## What it needs from you

- **A model.** Defaults to `openrouter:google/gemini-3.1-flash-lite`, read from `OPENROUTER_API_KEY`.
- **Chrome or Edge** if you want it to drive a browser.
- No Rust toolchain. The client comes prebuilt.

Keys live in the environment, never in a config file. To change the provider, put your own `%APPDATA%\drishti\config.toml` in place on Windows (`~/.config/drishti/config.toml` elsewhere) rather than editing anything in the tree.

## Where the code stands

Everything here is measured on commit `a4de241`, the commit that carried this file, and the commands that produce it are in `.github/workflows/ci.yml`.

- **Tests:** 3,584 in the suite, 3,562 passed, 22 skipped, 0 failed, 0 errors. The skips are named in the CI log; every one is a platform guard or a parity exclusion, not a test that quietly stopped running.
- **Types and lint:** `mypy --strict src/drishti` reports 0 errors in 184 files under the version pyproject pins, 2.4.1, on both 3.11 and 3.12 (CI run 49949938704). `ruff check src/drishti tests` is clean.
- **Coverage:** 77.03% statement and branch over `src/drishti`. The CI floor is 80% and it is **red** until that is met, so the ci badge above reads failing, which is the truth. The exclusions are named on the lines they exclude: the Windows injection calls in `actor.py`, the model download and removal in `audio/local_speech.py`, and `bench_live.py` whole, which drives a real provider against a real desktop by design.
- **The engine is ours:** the count lives in [`docs/ENGINE-RATIO.md`](docs/ENGINE-RATIO.md), regenerated from this tree by `scripts/engine_ratio.py` rather than written by hand, so it cannot rot here. The vendored Python brain and the vendored Rust clients both sit in the denominator, because both have to be replaced before the engine is ours.
- **The benchmark:** `scripts/benchmark_desktop.py` runs 20 fixed desktop tasks against a scripted provider and a bounded desktop substitute, offline, on loopback, with no model. At `8c00bd6` it passed 20/20 with 0 false successes, 0 silent failures and 0 infrastructure errors. That is a score for the harness and the routing, not for a model or a Windows desktop.

## What it does not do yet

- It has not been driven by hand on a real Windows machine. That is the next thing, and it is not a formality.
- The packaged client cannot capture the screen. `client/app.py` sends a frame only from a still picture passed as `--frames`, no client code grabs the desktop, and the brain never asks for one. Until that is wired, the exe opens on a real machine and does nothing.
- Coverage is 77.03% against the 80% floor, so the CI gate is red.
- There is no published release and no installer of our own yet; the draft has the binary.
- Voice has not met a microphone in this build.
- The recogniser that handles Telugu is not written. Your own model can be plugged in through the `command` backend without touching our code.
- The camera is never automatic. It turns on only when you ask, shows an indicator while it is on, and turns off with the task.

## Licence

MIT, Copyright (c) 2026 Samrudh Dwivedula.

Third-party code, its licences and the exact upstream commit are recorded in `docs/ATTRIBUTION.md`. Everything under `src/drishti` is ours.
