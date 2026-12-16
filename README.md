Drishti exists because the screen agents that shipped this year shipped for macOS first. A Windows machine with a Telugu speaker sitting at it was left out: the voice stack assumed English, the capture stack assumed a Mac, and the free models were never asked to read a Windows window. This is that idea, starting from the machine that got skipped.

![Drishti: one spoken sentence becomes two tasks, and two files land on disk](docs/design/images/drishti-hero.png)

<sub>One spoken sentence, the three states of the pill, and the two files that came out.</sub>

<!-- The demo slot. When the first real Windows recording exists, swap the line above for
     ![Drishti doing a task on Windows](docs/design/images/drishti-demo.gif) and rewrite the
     caption under it in the same sentence shape: what was said, what it did, what came out. -->

<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/svg/lockup-horizontal-dark.svg">
    <img src="assets/brand/svg/lockup-horizontal-light.svg" alt="Drishti" width="260">
  </picture>
</h1>

A voice and screen agent for Windows. You talk, it looks, it does.

```
winget install -e --id Python.Python.3.12
winget install -e --id Ollama.Ollama
```

Then double-click `install.bat` in the folder. It builds the environment, downloads the Windows client, checks its SHA-256 before installing, and tells you what is still missing.

<p>
  <img src="assets/brand/badges/badge-pre-alpha.svg" alt="pre-alpha" height="20">
  <img src="assets/brand/badges/badge-windows.svg" alt="Windows" height="20">
  <img src="assets/brand/badges/badge-mit.svg" alt="MIT licence" height="20">
  <sub>Python 3.11 and 3.12 &middot; 497 tests passing at this commit</sub>
</p>

## Contents

[What it does](#what-it-does) &middot; [What it is not](#what-it-is-not) &middot; [What is not there yet](#what-is-not-there-yet) &middot; [How much of this is the engine](#how-much-of-this-is-the-engine) &middot; [How it fits together](#how-it-fits-together) &middot; [Credits](#credits) &middot; [Licence](#licence)

Drishti listens in Telugu, Tenglish, Hindi and English, decides whether you asked for something or asked about something, splits one breath into several tasks, and carries them out: clicking and typing on screen, or writing the file itself when the answer is a file. Everything runs on your machine. Nothing is sent anywhere unless you add a free cloud key, and there is no paid fallback in the code.

## What it does

| What it does | How | What it does not do |
| --- | --- | --- |
| **Hears the language you actually speak** | Whisper per utterance, so Telugu, Tenglish, Hindi and English can change sentence by sentence | It does not get Telugu on its own right yet, and it does not make you pick a language first |
| **Treats a question as a question** | An intent gate sorts instruction, question, aside and dictation before anything is queued | It does not act on a question, and it does not guess silently: when it cannot tell, it asks one short question |
| **Takes several instructions in one breath** | A splitter turns one sentence into ordered tasks with one active at a time and a queue behind it | It does not run them in parallel, and it does not reorder them to look faster |
| **Writes the file instead of clicking through an app** | python-docx, python-pptx, openpyxl, Pillow and ffmpeg write docx, pptx, xlsx, png, gif, mp4, csv and md directly | It does not open the app it would have used, and the mouse does not move while it writes |
| **Acts on named things, not coordinates** | A window becomes a numbered element tree, and an action names an element; in a browser the click goes through the DOM | It does not resolve a stale index, and it does not fall back to a pixel point unless nothing else names the element |
| **Shows what it is doing, and can be taught** | A floating pill carries the six phases, including the transcript before anything acts; a recorded job replays as fixed steps | It does not record anything until you ask it to, and it does not act on a transcript you have not seen |

## What it is not

- **Not a chatbot.** There is no conversation to keep you in. It takes the sentence, does the thing, and gets out of the way.
- **Not a decision-maker.** It does not decide what you meant. When the gate cannot tell an instruction from a question, it asks rather than guesses.
- **Not connected.** Nothing leaves the machine unless you add a free model key yourself, and there is no paid fallback anywhere in the code.
- **Not finished.** Windows has not run it yet. That is the first line of the next section, not a footnote.

## What is not there yet

Specific, not hedged:

- **Windows only, and it has not run on Windows yet.** The Python side is covered by tests; `install.bat`, the MSI, the client and the brain have never run together on a real Windows machine. That first run is the next thing on the roadmap, and it is the only thing that proves the application.
- **Offline speech is not finished.** With `whisper small`, English and Hindi come out right and Tenglish keeps the intent, but Telugu on its own fails. The streaming path is tested on synthesised audio with an injected transcriber; a real microphone and a real model behind it have not run.
- **Native input and capture are unverified on real hardware.** SendInput, PostMessage, PrintWindow, BitBlt and DXGI are written and tested against fakes. Windows itself has not been asked to accept any of it. The Windows CI job is their first real run.
- **The macOS side of the vendored client is not ours and not our claim.** Drishti targets Windows.
- **Nothing is signed.** The installer is unsigned, so Windows will warn the first time.

## How much of this is the engine

Drishti is a layer on the **freefall** engine, which is MIT and vendored here whole at `027b9aa6bb363acadb06f3843113fe5f9ee093ae`.

**73% of the code in this repository is freefall: 33,666 lines in 158 files.** That is the brain (`src/freefall`: hub, session, task store, config), the clients (`clients/`) and the wire protocol (`protocol/`). **The other 27% is ours: 12,220 lines in 105 files.** Fifty-one of those files are the Drishti layer in `src/drishti`: the intent gate, the splitter and scheduler, the two lanes, the file builder, the speech backends, the free-model list, the element vocabulary and the UIA reader, the browser resolver, the capture ladder, the pill, the recorder, the skill runner, the launcher, the camera source and the command line. The rest are the 40 test files, the scripts that draw these images and the brand generator, which are our work too and are counted on our side.

The definition matters, so here it is: a line counts if it is code, with blank lines and comment-only lines removed, in `.py`, `.rs`, `.sh`, `.ps1` and `.bat` files that git tracks. Documentation, JSON, SVG and images are not code and are not counted. Recount it yourself in one command, at this commit:

```
python scripts/engine_ratio.py
```

Three engine files carry our edits, and they are named here so nobody has to guess which lines are upstream's: `src/freefall/server/session.py` (the queue split and the indicator hooks), `src/freefall/capture/backends.py` and `src/freefall/cli.py` (the capture ladder option). Everything else under `src/freefall`, all of `clients/` and all of `protocol/` is byte-identical to the pinned commit. `NOTICE` records the vendoring, `PINNED.txt` the commit, and `freefall-MIT.txt` the upstream licence, byte-identical.

## How it fits together

![Drishti, end to end: what comes in, what decides, what acts, what shows](docs/design/images/drishti-architecture.svg)

One utterance is heard, gated, split, carried out and shown, left to right. Every row is a module in this tree, and the mark beside it says how far it has been proved: filled means a test runs it on every push, dashed means written and waiting for the first Windows run, hollow means not written.

The parts that act are four, tried in order: an app's HTTP surface (not written), the DOM over CDP, UI Automation, then a pixel point from the vision model. The first three name an element; the last one guesses, and says so.

## Credits

The code in `src/drishti` is ours. Where an idea came from another project, it is credited here and in `NOTICE`, and no files were copied from those projects.

- **freefall** (MIT): the engine, vendored whole at `027b9aa6bb`, and the idea of a task store with one active task and a queue behind it.
- **cua** (MIT): the PrintWindow, BitBlt and DXGI capture ladder, and a background and foreground delivery contract.
- **Windows-Use** (MIT): a control-type to UIA-pattern vocabulary with a cached tree.
- **wr-web/openskydive** (Apache-2.0): a low-level mouse hook that tells a real click from injected input.
- **EschatiaLabs/localdive** (Apache-2.0): choosing among a short list of labelled actions by reading first-token logprobs instead of generating a plan.
- **UI-TARS** (Apache-2.0): the normalised 0 to 1000 action schema, used as a reference point.

No GPL or AGPL code, tables or constants are used anywhere in this tree.

## Licence

MIT for our layer. The vendored engine keeps its own MIT licence, unchanged, in `freefall-MIT.txt`, and `NOTICE` records what came from where.

---

The suite runs on Python 3.11 and 3.12: `497 passed, 5 skipped` at this commit, with `ruff` and `mypy --strict` clean. The numbers above come from `python scripts/engine_ratio.py` and from running `pytest` in this tree; nothing here is quoted from a README.
