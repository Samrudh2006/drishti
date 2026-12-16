# Drishti

A desktop agent for Windows that you talk to. Hold Ctrl+Alt+Space, say what you want, and it works the window in front of you: it reads what is on screen, clicks controls by their name where the app exposes one, types, and takes several instructions in a row, running them in order with the rest queued and visible in the pill.

Drishti is the Sanskrit word for sight. The project is a Windows port of [Freefall](https://github.com/walidboulanouar/freefall), which bills itself as macOS 14 or later, and whose Windows client is the one you launch here.

## Read this before you install

This is early, and the honest state matters more than the pitch.

- **Nothing Windows-specific has been run by hand on a real Windows desktop yet.** The capture calls, the UI Automation reads, the pill window and real keystrokes are covered by tests against fakes and by a Windows CI runner, and that is not the same thing as sitting in front of the machine. Expect to find things.
- **The executable you launch is the vendored Freefall Windows client, not ours.** Our own client is unfinished. What we have written is the brain that drives it.
- **Speech recognition is measured for English, Hindi and mixed Tenglish. Telugu on its own is not measured.**
- **You need two API keys** for the parts that use a model and a speech service. Typing and the direct file tools work without them.

## What it does

You speak or type. It decides what the request means, splits it into the separate things you asked for, and runs them one at a time, keeping the rest queued.

While a task runs, a small pill sits at the bottom of the screen and shows the plan: which step is running, which are done, which are queued behind, and what comes next. You can stop it, and the stop takes effect immediately for anything that has not been sent. A line already sent to the client has already happened and cannot be recalled.

The pill has seven states: hold, listen, confirm, say, plan, stopped, error. Each has its own mark.

Some requests are better done without touching the screen at all, so those go to direct tools instead: editing a file, creating one, having a model write an edit, and building a document. When one of those runs, you are told what happened. If that message cannot be delivered, the task ends with an error saying what could not be delivered, rather than quietly reporting success, because a task you were not told about is not finished.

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

`install.bat` creates a virtual environment, installs the package, installs the speech library, and fetches the pinned Windows client installer after checking its SHA256 against the pinned value. If `freefall-windows` is already on your PATH it skips that last step.

`run.bat` starts the brain on port 8765 and launches the client in dry-run, which means it plans and shows you what it would do without doing it. It also prints the command for letting it act:

```
freefall-windows --brain ws://127.0.0.1:8765/v1/session --mode background
```

Two things `run.bat` does not do: it sets no keys, and it does not check that port 8765 is free before starting.

## What it needs from you

- **A model.** Defaults to `openrouter:google/gemini-3.1-flash-lite`, read from `OPENROUTER_API_KEY`.
- **A speech service.** Defaults to `openai:gpt-4o-mini-transcribe`, read from `OPENAI_API_KEY`. Only needed for voice.
- **Chrome or Edge** if you want it to drive a browser.
- No Rust toolchain. The client comes as a prebuilt installer.

Keys live in the environment, never in a config file. To change the provider or the speech model, put your own `~/.config/freefall/config.toml` in place rather than editing anything in the tree.

## What it does not do yet

- It has not been driven by hand on a real Windows machine. That is the next thing, and it is not a formality.
- Driving a browser on the CI runner fails and we do not yet know why. The failure now prints the browser's path, its version and its stderr, so the next run can say.
- Telugu alone is unmeasured.
- The camera is never automatic. It turns on only when you ask, shows an indicator while it is on, and turns off with the task.
- There is no installer of our own. `packaging/drishti.spec` exists and has never been run.
- No macOS support of our own. The vendored tree has macOS paths we have not touched.

## Tests

1449 passed, 14 skipped, on Linux at 0245745. Of the 14 skips, 7 are parity cases where a command is not accepted by both engines, 5 need Windows and 2 need Xvfb and Chromium. `mypy --strict` and `ruff` are clean.

## What is ours and what is not

The engine is vendored from Freefall, pinned at `027b9aa6bb363acadb06f3843113fe5f9ee093ae`, MIT. That is most of the code: the Python brain we started from, the Rust clients and the protocol.

Ours is everything under `src/drishti`, plus `scripts/`, `skills/`, `tests/` and `docs/`. That is 14,521 lines against 32,885 vendored, 30.6% of the tree.

Ideas taken, with no code copied: [openskydive](https://github.com/wr-web/openskydive) (Apache-2.0) for cancelling a running task on a real click and ignoring injected input, and [localdive](https://github.com/EschatiaLabs/localdive) (Apache-2.0) for scoring a short list of labelled actions and reading first-token logprobs.

MIT. Copyright (c) 2026 Samrudh Dwivedula.
