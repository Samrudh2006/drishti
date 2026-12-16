# Drishti

A desktop agent for Windows that you talk to. Hold Ctrl+Alt+Space, say what you want, and it works the window in front of you: it reads what is on screen, clicks a control by its name where the app exposes one, types, and takes several instructions in a row, running them in order with the rest queued and visible in the pill.

Drishti is the Sanskrit word for sight.

## Read this first

This is early, and the honest state matters more than the pitch.

- **Nothing Windows-specific has been run by hand on a real Windows desktop yet.** The capture calls, the UI Automation reads, the pill window and real keystrokes are covered by tests against fakes and by a Windows CI runner, and that is not the same thing as sitting in front of the machine. Expect to find things.
- **The Windows client is being rebuilt in-house.** Until it ships, the client you launch is a prebuilt binary from a pinned upstream release, checked by SHA-256 at install. The brain that drives it is ours.
- **Speech recognition is measured for English and Hindi. Telugu on its own is not measured.**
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

`install.bat` creates a virtual environment, installs the package, installs the speech library, and fetches the pinned Windows client after checking its SHA-256. If the client is already on your PATH it skips that last step.

`run.bat` starts the brain on port 8765 and launches the client in dry-run, which means it plans and shows you what it would do without doing it. It also prints the command for letting it act, which today belongs to the prebuilt client and is in `docs/WINDOWS.md`; it changes when our own client ships.

Two things `run.bat` does not do: it sets no keys, and it does not check that port 8765 is free before starting.

## What it needs from you

- **A model.** Defaults to `openrouter:google/gemini-3.1-flash-lite`, read from `OPENROUTER_API_KEY`.
- **A speech service.** Defaults to `openai:gpt-4o-mini-transcribe`, read from `OPENAI_API_KEY`. Only needed for voice.
- **Chrome or Edge** if you want it to drive a browser.
- No Rust toolchain. The client comes prebuilt.

Keys live in the environment, never in a config file. To change the provider or the speech model, put your own `~/.config/drishti/config.toml` in place rather than editing anything in the tree.

## What it does not do yet

- It has not been driven by hand on a real Windows machine. That is the next thing, and it is not a formality.
- The client is being rebuilt in-house; until then it is a pinned upstream binary.
- Driving a browser on the CI runner is not reliable yet. The browser path prints the executable, its version and its stderr when it cannot launch; the CI session that is failing does not print those yet.
- Telugu alone is unmeasured.
- The camera is never automatic. It turns on only when you ask, shows an indicator while it is on, and turns off with the task.
- There is no installer of our own yet.

## Tests

Run `pytest`. The suite covers the brain, the pill, the direct tools, the router and the protocol. `mypy --strict` and `ruff` are clean.

## Licence

MIT, Copyright (c) 2026 Samrudh Dwivedula.

Third-party code, its licences and the exact upstream commit are recorded in `docs/ATTRIBUTION.md`. Everything under `src/drishti` is ours.
