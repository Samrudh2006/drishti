# Drishti

A desktop agent for Windows that you talk to. Hold Ctrl+Alt+Space, say what you want, and it works the window in front of you: it reads what is on screen, clicks a control by its name where the app exposes one, types, and takes several instructions in a row, running them in order with the rest queued and visible in the pill. It is built and tested, and it has not yet been driven by hand on a real desktop, so read the next section before you trust it with anything.

Drishti is the Sanskrit word for sight.

## Read this first

This is early, and the honest state matters more than the pitch.

- **Built and tested, not yet verified on a real desktop.** Every model call in the suite is a mock or a scripted plan, every screen is a frame built in code, every key press is a table lookup and voice is audio buffers. Two tests do measure real programs: `tests/test_browser_cdp.py` launches a real headless Chromium and drives its own clicks and keystrokes through it, and `tests/test_focus_x11.py` does the same for X11 focus. Neither is a Windows desktop. Nobody has yet sat in front of a Windows laptop and used this.
- **Our own Windows client now builds and starts.** `drishti-client.exe` is built on a Windows runner, started, connected to a brain on loopback, completes a session and exits 0 - that check is in CI and passes. It is not published yet: there is a draft release with the binary and the film, and until it is published `install.bat` still fetches the pinned upstream client it always fetched.
- **Voice is wired, not proven.** The speech path is built and tested against buffers; it has not met a real microphone in this build.
- **You need a model.** The default is a hosted provider, `openrouter:google/gemini-3.1-flash-lite`, read from `OPENROUTER_API_KEY`; with no key a task that needs a model fails with a sentence naming it. A local model is supported and is the setting to choose if nothing should leave the machine. Typing and the direct file tools need no key.

## What it does

You speak or type. It decides what the request means, splits it into the separate things you asked for, and runs them one at a time, keeping the rest queued.

While a task runs, a small pill sits at the bottom of the screen and shows the plan: which step is running, which are done, which are queued behind, and what comes next. You can stop it, and the stop takes effect immediately for anything that has not been sent. A line already sent to the client has already happened and cannot be recalled.

The pill has seven states - hold, listen, confirm, say, plan, stopped, error - drawn as five marks by `src/drishti/pill/mark.py`: confirm and say share the thinking mark, and hold and stopped share the idle one.

Some requests are better done without touching the screen, so those go to direct tools instead: editing a file, creating one, having a model write an edit, and building a document. When one of those runs you are told what happened. If that message cannot be delivered, the task ends with an error saying what could not be delivered rather than quietly reporting success, because a task you were not told about is not finished.

There is one rule in that router worth knowing: a request that sounds like the name of a document builds a document, unless a window is in front of you or you named one, in which case it types into the window. The screen is evidence the words do not have.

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

The client we build ourselves is `drishti-client.exe`, produced by `.github/workflows/client-exe.yml`. When there is a published release it will be the thing to download; until then it is built and self-tested in CI and the installer keeps using the pinned binary.

## What it needs from you

- **A model.** Defaults to `openrouter:google/gemini-3.1-flash-lite`, read from `OPENROUTER_API_KEY`.
- **Chrome or Edge** if you want it to drive a browser.
- No Rust toolchain. The client comes prebuilt.

Keys live in the environment, never in a config file. To change the provider, put your own `%APPDATA%\drishti\config.toml` in place on Windows (`~/.config/drishti/config.toml` elsewhere) rather than editing anything in the tree.

## Where the code stands

Everything here is measured on the commit that carried this file.

- **Tests:** 3,477 in the suite, 3,455 passed, 22 skipped, 0 failed, 0 errors, measured at `8c00bd6`. The skips are named in the CI log; every one is a platform guard or a parity exclusion, not a test that quietly stopped running.
- **Types and lint:** `mypy --strict src/drishti` reports 0 errors in 178 files under the version pyproject pins (2.4.1). `ruff check src tests` is clean.
- **Coverage:** 75.29% statement and branch over `src/drishti`. The CI floor is 80% and it is **red** until it is met. The exclusions are named on the lines they exclude: the Windows injection calls in `actor.py`, the model download and removal in `audio/local_speech.py`, and `bench_live.py` whole, which drives a real provider against a real desktop by design.
- **The engine is ours:** 73.2% of the Python in this tree is Drishti's own code (36,563 lines against 13,370 in the vendored tree), and the number is regenerated by `scripts/engine_ratio.py` into `docs/ENGINE-RATIO.md`.
- **The benchmark:** `scripts/benchmark_desktop.py` runs 20 fixed desktop tasks against a scripted provider and a bounded desktop substitute - offline, loopback, no model. It passes 20/20 with 0 false successes, 0 silent failures and 0 infrastructure errors. That is a score for the harness and the routing, not for a model or a Windows desktop.

## What it does not do yet

- It has not been driven by hand on a real Windows machine. That is the next thing, and it is not a formality.
- There is no published release and no installer of our own yet; the draft has the binary.
- Voice has not met a microphone in this build.
- The recogniser that handles Telugu is not written. Your own model can be plugged in through the `command` backend without touching our code.
- The camera is never automatic. It turns on only when you ask, shows an indicator while it is on, and turns off with the task.

## Licence

MIT, Copyright (c) 2026 Samrudh Dwivedula.

Third-party code, its licences and the exact upstream commit are recorded in `docs/ATTRIBUTION.md`. Everything under `src/drishti` is ours.
