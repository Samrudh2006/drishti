# Drishti

A local voice-and-screen agent for Windows: you talk or type, it sees the screen
and clicks, types and navigates for you, and it builds the files a screen agent
is bad at (documents, decks, images, video) directly.

This is an early build. It is Windows-only for now, and parts of it have not
been run on Windows yet. Read "What works" and "What is not verified" before you
rely on it.

## How it is built

Drishti is a layer on top of **freefall**, an open-source computer-use engine
(MIT). The engine is vendored whole in this repository at commit
`027b9aa6bb363acadb06f3843113fe5f9ee093ae`:

- `src/freefall/` - the Python brain: WebSocket hub, decider, providers, task store
- `clients/` - the Rust clients, including the Windows client
  (Windows.Graphics.Capture, UI Automation, PostMessage background input,
  SendInput drive mode)
- `protocol/freefall-protocol.v1.json` - the wire protocol

Our own code is in `src/drishti/`: the task splitter, the file builder, the
speech backends, the free-model list, the command line, and the install and run
scripts.

Vendored code stays under its own licence and is not ours: see
`LICENSE-freefall`, `NOTICE` and `PINNED.txt`. The upstream README is kept as
`README-freefall.md`.

## What works today

- `drishti make "<ask>" [--format pptx|docx|png|mp4]` builds a real file on disk
  (python-pptx, python-docx, Pillow, and ffmpeg for video).
- `drishti do "<one or several instructions>"` splits one utterance into several
  tasks and runs them in order. A failed task does not drop the rest; the
  summary says what failed and why.
- `drishti free-models` (and `drishti models` for JSON) lists the OpenRouter
  free vision models: every ID ends in `:free`, has image input, and was checked
  against the models API for zero prompt and completion price. There is no paid
  fallback anywhere.
- Speech backends behind one interface: `whisper` (faster-whisper) and
  `command` (your own STT or TTS program).
- One utterance can carry several instructions: the splitter turns it into a
  queue of tasks and the engine's live session drains that queue after each task
  closes, so a second instruction is not lost while the first runs.
- `src/drishti/changed_rect.py` is the frame-diff algorithm the Windows client
  needs: it returns the bounding box of the blocks that actually changed, so the
  brain can treat "nothing that matters moved" as such. The Rust call site is in
  `patches/windows-changed-rect/` and is **a patch, not wired into the build**.
- `drishti indicator` shows the floating listening strip and walks it through
  its states, so you can see it before you trust it.
- `src/drishti/harness.py` is a protocol conformance client: it speaks the
  vendored protocol over loopback WebSocket the way a real client does, so the
  brain's task queue can be exercised end to end with no screen. The tests run a
  two-task utterance against the running brain, with the engine's own demo model
  as the only stub.
- `drishti doctor` checks the machine; `drishti serve` runs the brain on
  `ws://127.0.0.1:8765/v1/session`.
- `install.bat` sets up the virtual environment, installs Drishti and the
  engine, adds multilingual speech, downloads the official Windows client MSI
  (`Freefall-windows-x64.msi`, v0.2.0), checks its SHA-256 against the published
  one before installing, and runs `drishti doctor`. No Rust toolchain is needed.
- `run.bat` starts the brain and then the screen client.

## What is not verified

- **The Windows path has not been run end to end by us.** `install.bat`, the
  MSI, the client and the brain have not been run together on a Windows machine.
  The Python side is exercised by the test suite; the Windows side is not.
- **Nothing here has driven a real screen.** The vendored Rust client carries
  continuous capture and background input, but no command from this brain has
  reached that client on Windows yet, so capture, clicks and the indicator are
  unexecuted on a real desktop.
- **The frame stream carries no change rectangle.** The engine streams frames
  continuously and the loop reads a live frame buffer rather than one screenshot
  per step, but the Windows client sends `changed_rect: null`, so the brain
  compares whole frames. That works; it just cannot tell "a cursor blinked" from
  "a dialog opened". `changed_rect` is implemented and tested in Python here; the
  client-side patch that would use it is not applied to the build.
- **The live-session queue is covered by a test that stubs the plan body**, which
  needs a model and a screen. The queue itself, the drain after each task and the
  guard that fails safe to one task are exercised; the model call is not.
- **Telugu speech is not reliable.** With `whisper small`: English is exact,
  Hindi comes out correct in Devanagari, Tenglish keeps the English words and
  the intent, and Telugu alone fails. Use the `command` backend with your own
  Telugu model for that.
- **No benchmarks are quoted here.** Numbers that matter are the engine's own
  and have to come from the machine it runs on: `drishti doctor`,
  `python -m freefall bench`.

## Tests

```
python -m pytest
```

Python 3.11 or newer. The suite has 87 tests and all of them pass on the tree in
this commit. No other test count or timing is claimed anywhere in this
repository.

## Licence

MIT for our layer (`LICENSE`). The vendored engine is MIT
(`LICENSE-freefall`); see `NOTICE` for what came from where.
