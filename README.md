![Drishti: one spoken sentence becomes two tasks, and two files land on disk](docs/design/images/drishti-hero.png)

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

Drishti listens in Telugu, Tenglish, Hindi and English, decides whether you asked for something or asked about something, splits one breath into several tasks, and carries them out: clicking and typing on screen, or writing the file itself when the answer is a file. Everything runs on your machine. Nothing is sent anywhere unless you add a free cloud key, and there is no paid fallback in the code.

## What it does

- **It hears the language you actually speak.** Telugu, Tenglish, Hindi and English in one sentence, detected per utterance, so the language can change between sentences.
- **A question is not an instruction.** "Why all this OBS?" gets answered, not acted on. The gate decides instruction, question, aside or dictation before anything is queued, and asks one short question when it cannot tell.
- **Several instructions in one breath.** "Make a poster about the demo, then write a report about the launch" becomes two tasks that run in order. A failure does not drop the rest.
- **It writes the file instead of clicking through an app.** docx, pptx, xlsx, png, gif, mp4, csv, md, written directly by python-docx, python-pptx, openpyxl, Pillow and ffmpeg. No Office window opens and the mouse does not move.
- **It acts on named things, not coordinates.** A window is read into a numbered element tree and an action names an element; a stale index is refused rather than resolved. In a browser the click goes through the DOM, so your keyboard focus stays where you left it.
- **It shows what it is doing, and it can be taught.** A small floating pill carries the six phases, including the transcript before anything acts on it. Do a job once and it becomes a skill that replays as fixed steps.

## See a run

![A real run: one sentence, two tasks, two files on disk](docs/design/images/drishti-demo.gif)

One sentence in, two files out, recorded on the Linux machine where the suite runs. `drishti do "make a poster about the demo, then write a report about the launch"` splits into two tasks, runs them in order, and writes `the-demo.png` and `the-launch.docx` itself. Nothing in that recording is a mockup.

## What is not there yet

Specific, not hedged:

- **Windows only, and it has not run on Windows yet.** The Python side is covered by tests; `install.bat`, the MSI, the client and the brain have never run together on a real Windows machine. That first run is the next thing on the roadmap, and it is the only thing that proves the application.
- **Offline speech is not finished.** With `whisper small`, English and Hindi come out right and Tenglish keeps the intent, but Telugu on its own fails. The streaming path is tested on synthesised audio with an injected transcriber; a real microphone and a real model behind it have not run.
- **Native input and capture are unverified on real hardware.** SendInput, PostMessage, PrintWindow, BitBlt and DXGI are written and tested against fakes. Windows itself has not been asked to accept any of it. The Windows CI job is their first real run.
- **The macOS side of the vendored client is not ours and not our claim.** Drishti targets Windows.
- **Nothing is signed.** The installer is unsigned, so Windows will warn the first time.

## How much of this is the engine

Drishti is a layer on the **freefall** engine, which is MIT and vendored here whole at `027b9aa6bb363acadb06f3843113fe5f9ee093ae`.

**73% of the code in this repository is freefall: 33,666 lines in 158 files.** That is the brain (`src/freefall`: hub, session, task store, config), the clients (`clients/`) and the wire protocol (`protocol/`). **The other 27% is ours: 12,597 lines in 109 files.** Fifty-one of those files are the Drishti layer in `src/drishti`: the intent gate, the splitter and scheduler, the two lanes, the file builder, the speech backends, the free-model list, the element vocabulary and the UIA reader, the browser resolver, the capture ladder, the pill, the recorder, the skill runner, the launcher, the camera source and the command line. The rest are the 40 test files, the scripts that draw these images and the brand generator, which are our work too and are counted on our side.

The definition matters, so here it is: a line counts if it is code, with blank lines and comment-only lines removed, in `.py`, `.rs`, `.sh`, `.ps1` and `.bat` files that git tracks. Documentation, JSON, SVG and images are not code and are not counted. Recount it yourself in one command, at this commit:

```
python scripts/engine_ratio.py
```

Three engine files carry our edits, and they are named here so nobody has to guess which lines are upstream's: `src/freefall/server/session.py` (the queue split and the indicator hooks), `src/freefall/capture/backends.py` and `src/freefall/cli.py` (the capture ladder option). Everything else under `src/freefall`, all of `clients/` and all of `protocol/` is byte-identical to the pinned commit. `NOTICE` records the vendoring, `PINNED.txt` the commit, and `freefall-LICENSE.txt` the upstream licence, byte-identical.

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

MIT for our layer. The vendored engine keeps its own MIT licence, unchanged, in `freefall-LICENSE.txt`, and `NOTICE` records what came from where.

---

The suite runs on Python 3.11 and 3.12: `497 passed, 5 skipped` at this commit, with `ruff` and `mypy --strict` clean. The numbers above come from `python scripts/engine_ratio.py` and from running `pytest` in this tree; nothing here is quoted from a README.
