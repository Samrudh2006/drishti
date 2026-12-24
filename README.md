<p align="center"><img src="assets/brand/drishti-tile.png" alt="Drishti" width="112"></p>

# Drishti

A desktop agent for Windows that you talk to. Hold **Ctrl+Alt+Space**, say what you want, and it works the window in front of you: it reads the screen as a list of named controls, clicks or types the one you named, and takes several instructions in a row. It hears **Telugu** and **Hindi** on your own machine as well as English - 11.39% and 9.51% word error rate on 30 pinned read sentences each, with the conditions in [the speech tables](#speech) - and Telugu commands are not measured yet. Drishti is the Sanskrit word for sight.

**Why this one, in three lines.** It transcribes Telugu on the machine, which is the axis this project was started for: no project in the comparison publishes a Telugu or Hindi word error rate, and the one that answers Telugu does it from a fixed list of phrases, which is a grammar and not transcription. It acts on a control **by name** rather than at a pixel, so a line that names nothing is refused instead of guessed. And every line is **priced before it runs** - three tiers, a per-app permission, and the plan's hash bound to the run - so an ordinary click is allowed and a click on something named Send asks. The comparison, cell by cell with its sources, is [further down](#how-it-compares).

Windows · no Python unless you run from source · a model key or a local model · unsigned preview, **v0.3.4**

![ci](https://img.shields.io/github/actions/workflow/status/Samrudh2006/drishti/ci.yml?label=ci)
![packaged client](https://img.shields.io/github/actions/workflow/status/Samrudh2006/drishti/client-exe.yml?label=packaged%20client)
![python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-3776ab)
![voice](https://img.shields.io/badge/voice-Telugu%20%7C%20Hindi%20%7C%20English-E9A13B)
![licence](https://img.shields.io/badge/licence-MIT-3da639)

**Contents** - [What it does](#what-it-does) - [What is new, and what each of it has not proved](#what-is-new-and-what-each-of-it-has-not-proved) - [The mark](#the-mark) - [The seven states](#the-seven-states) - [The pill panel](#the-pill-panel) - [How a line reaches the screen](#how-a-line-reaches-the-screen) - [How it decides what to click](#how-it-decides-what-to-click) - [The site](#the-site) - [How it compares](#how-it-compares) - [Install](#install) - [What it needs from you](#what-it-needs-from-you) - [Where the code stands](#where-the-code-stands) - [What it does not do yet](#what-it-does-not-do-yet) - [Licence](#licence)

<img src="assets/screenshot-windows-crop.png" alt="The packaged client on a Windows Server 2025 CI runner: Notepad with its status bar reading Ln 1, Col 39, the runner's console with the run log behind it, and the Windows taskbar along the bottom" width="820">

The packaged client on a Windows runner, cropped from below the typed line down. The status bar reads Ln 1, Col 39, so the line is in the field and it is 38 characters long; the console behind it is the runner's own log, and the taskbar carries the `Test Mode` watermark because this is a CI runner and not a laptop.

What this run did: `drishti-client.exe` opened a session against Notepad, the brain captured its own desktop, the engine planned three steps and the client carried all three out, the click landed at the point the frame maps to, and the client exited 0. What it is not: a laptop (it is a CI runner desktop, taskbar and `Test Mode` watermark included, and nothing here is cropped out), and a demonstration of the confirmation path, because there is nobody on a runner to answer a confirmation, so that path is not shown.

**Download the preview.** [Drishti-0.3.4-setup.exe](https://github.com/Samrudh2006/drishti/releases/download/v0.3.4/Drishti-0.3.4-setup.exe), 102,396,390 bytes. The link starts the download. From a terminal, the same file:

```
curl.exe -L -o Drishti-0.3.4-setup.exe https://github.com/Samrudh2006/drishti/releases/download/v0.3.4/Drishti-0.3.4-setup.exe
```

`curl.exe`, not `curl`: PowerShell aliases `curl` to `Invoke-WebRequest`, which does not take those flags. Then check what you downloaded before you run it:

SHA-256 `5eaeac0597b0f20880f959283d06a5115c8a6835fd386e54266abcc83f7d5cdc`

0.3.4 is what this README describes and what you can download, and `src/drishti/__init__.py` reads `0.3.4` too. Main carries commits after the `v0.3.4` tag that are not in that build: they are fixes to the app list and to a test that raced the clock, not new features. Two things are worth saying plainly before you download it. The hotkey chord has not been seen working on a painted screen, because every Windows run so far has been on a runner with a scripted planner and nobody has held the keys. And the pill excludes itself from screen capture on purpose - `SetWindowDisplayAffinity` with `WDA_EXCLUDEFROMCAPTURE` in `src/drishti/pill/win.py`, so it never lands in a recording or a screenshot. That is a design property, not a fault, and it has a consequence worth knowing: no picture of it exists, and our automated checks cannot see it. It is drawn and proven to paint in a real window, but how it looks on a real desktop is something only a real desktop shows.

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
- **A confirmation has not been answered by a person, and the path now carries an answer.** No build approves one by itself: a confirm request is answered with a person's answer or with a no. A runner has nobody, so the line is refused rather than clicked - the right behaviour, and not the same thing as the path being proven. What is proven is the path: a stand-in person answers through the client's own `confirm.reply` door and the answer is judged by the gate's own rule - a yes runs, a no does not, silence is a no, a yes after the deadline is not an answer, and the side that asked cannot answer itself (`tests/test_confirmation_answered.py`). What is still unproven is a person pressing the button on a real desktop.
- **Voice is wired, not proven.** The speech path is built and tested against buffers; it has not met a real microphone in this build.
- **Practice needs nothing, and is the fastest way to see it work.** `drishti-client.exe --practice` opens a canvas inside our own page: hold the three keys, say what you want, watch it press the control you named. No model, no key, no network, no permission, and nothing on your desktop is touched. It ends by naming where the key goes. What it measured and what it deliberately does not do: [docs/PRACTICE.md](docs/PRACTICE.md).
- **You need a model, and it can be the one on your machine.** The default is a hosted provider, `openrouter:google/gemini-3.1-flash-lite`, read from `OPENROUTER_API_KEY`. A local model is supported and is the setting to choose if nothing should leave the machine; and when no key is set and a vision model is already running under Ollama, that model answers, with one sentence saying so, instead of the run ending on a missing key. `offline = true` makes that a promise: no hosted provider is built and every network feature refuses by name. Typing and the direct file tools need no key either. [docs/LOCAL-MODELS.md](docs/LOCAL-MODELS.md) says what a local model does worse and what has not been measured.

## What it does

You speak or type. It decides what the request means, splits it into the separate things you asked for, and runs them one at a time, keeping the rest queued.

Each line is routed before it is planned. `route()` in `src/drishti/deliver.py` answers one of three: `artifact` builds the file, `media` sends a playback key, `screen` works the window in front of you. A noun that names a document with a making verb builds the document; the same noun without one, or with a screen hint in it, goes to the screen. The screen is evidence the words do not have.

While a task runs, a small panel sits at the top of the screen and shows the plan: which step is running, which are done, which are still pending. In the loop a person runs, `drishti talk`, the pill is fed from the session's own state (`src/drishti/live.py`) and painted by `src/drishti/pill/win.py`. The `serve` path that `run.bat` starts now feeds the same panel from the session itself: `src/drishti/pill/feed.py` turns the plan, each posted line and its acknowledgement into a step, the session calls it, and `serve` attaches the pill's window when the machine can open one (`tests/test_session_pill.py`). What is still unproven is unchanged: no session has painted a pill on a real desktop, so no picture of it exists.

For phone access away from home, see [Phone access with Cloudflare Tunnel](docs/PHONE-TUNNEL.md). It is off by default.

A stop ends the run at the next step. What has already happened stays happened, and `drishti undo` is the honest part of that: it takes back the last line the agent typed, or the last few, one backspace per character with the field read before the first press and after every one, and it says plainly when a line cannot be taken back - a click, a key press, a drag, a scroll and an open each name the reason instead of pretending. Every reversal is written into the same action journal as its own line, so the log holds what was done and what was taken back. That journal is `journal.jsonl` in the app's runs folder, kept for every session, and `drishti undo --dry-run` prints what it would take back without touching anything. The other half of a stop is the handoff: a run that stopped part-way keeps what it was doing, so "continue" picks it up from the screen as it is now, never repeating a line that already worked, and says what changed while he had the machine. `drishti handoff` shows what is waiting; `drishti watch "download complete"` is the same idea for the screen, a condition rather than a clock. Both are in `docs/WATCH-AND-HANDOFF.md`.

Ask it about the screen instead and it answers instead of acting: `drishti look "what is this error"`, or the same question out loud in the talk loop. One frame, read by a vision model on this machine and dropped: a hosted model is refused before the picture is taken, a field that may be a password means no picture at all, and a machine with no local vision model is told which command gets one rather than guessing (`docs/SCREEN-ANSWER.md`).

## What is new, and what each of it has not proved

The changes between the last download and this one are listed in [the release notes for 0.3.4](https://github.com/Samrudh2006/drishti/releases/tag/v0.3.4). Each line below says what it does and, next to it, what it has not proved yet - because a feature list without the second column is a brochure.

| What it does | What it has not proved |
|---|---|
| **Draws in Paint.** "Open Paint and put a donkey on the canvas" is answered in code, not by a model guessing a hundred coordinates: a subject becomes a set of strokes in a unit square, so the same drawing fits any canvas. Four figures are in the tree, each drawn as lines | Four subjects, and only four. It is not free drawing, and the 36-stroke budget is there because a stroke is a `drag`, the verb the client and the gate already carried |
| **Learns a skill from a finished run**, and keeps a lesson per app when a job failed once and then worked | The learned steps are a plan handed to the planner, not a replay. A skill that ships with a recording still replays exactly; a learned one does not. No test in that file touches a real window |
| **Watches for something on screen** and speaks when it appears: `drishti watch "download complete" --window Chrome` | A watch reads accessibility text only, so a phrase drawn in a canvas, a video frame or a scanned page is still a miss there. The element table the planner sees is different: when a window publishes no controls, the frame is read as text with a box per label, offline, by tesseract - and the table says which reader answered (`uia+ocr`, `atspi+ocr`, `ocr`) |
| **Hands the machine back and forth** mid-task without the work being done twice | A handoff refuses when it cannot read the screen, and says so, rather than resuming on a guess |
| **Drives media by key, not by pixel.** Play, pause, next, volume go out as media keys; what is playing is read from the system transport controls, which name the track, the artist and the app | A player it cannot drive quickly is left to the planner exactly as before, and a request it cannot serve says so in one sentence |
| **Prices every line before it runs.** Three tiers, per-app permissions, and the plan's hash bound to the run, enforced in the gate and again in the sink | The tier is read from the target's names, which are the app's own text. A control named in a way none of the words cover is classified by its tier's default, and the gate's risk score still answers for it |
| **Finds a control when the name is close.** Five rungs - exact, variant, contained, beside, one re-read of a stale frame - and a tie stops and asks rather than picking | Measured on 208 perturbed pairs: 206 recovered, 2 missed by design (one-letter names), 0 wrong, 0 guessed, with `wrong` and `guessed` asserted zero in a test. A control whose name merely contains the asked-for word can do more than the person meant; uniqueness, the tier rule and a log naming the exact control are the guards. A recovered "Close" is irreversible and asks, exactly like a typed one |
| **Appends a row to a sheet and a section to a document inside the brain**, rather than by clicking | Proved against a page with the same shape, not against Google's own markup. That is the next test, on a live document and a live sheet |
| **Times the wait a spoken request actually costs**, in six segments from the recogniser's end-of-speech to the first line carried out | The instrument exists and the row has **no number**. `docs/MEASURED.md` names the hole and the method instead of leaving it blank |

Also landed, in one line each: several file asks in one utterance, run in parallel; clock automations that survive a closed app; a confirmation that tells a question it showed from an answer it was given; an approved plan that executes its own steps, which takes an ordinary task from two model calls to one; `run`, `read` and `write` as verbs with the output reaching the loop; and clipboard read and write.

**One limit that belongs with those.** The 40-task harness has **no baseline**: it has not yet run against a model, so there is no score to quote. The badges behind the claim above, as this is written on 22 December 2026: `client-exe` drove a real Windows desktop on the last four heads on main (`fd3ed15a`, `ca00395f`, `5143c5f8`, `61fca975`), its press step counting the probe window's own presses and requiring exactly one. `windows-engine` drove one on `fd3ed15a`, `ca00395f` and `5143c5f8`, and is red at `61fca975`: twice on the `typing-into` scenario (run 51120214627, attempts 1 and 2) the engine refused a step because the frame it was read from was 2.0 s and then 2.3 s old, while the brain's event loop had gone 1.7 s and 1.1 s without running. The engine stops there rather than click a target that may have moved; the 2 s freshness rule is the product's own guard and not the runner's, and that head changes a window label and nothing else. `windows-session` is red on every head, and all three of its red jobs are the runner rather than the product: `ours` does not build a packaged client, so the step that presses a control by name has nothing to press and throws "no packaged client was built, so nothing in this job can press a control by name"; `first-run` never renders the page on a hosted runner and says so, "no photograph was written, so this run photographed nothing ... this is a missing measurement, not a product fault"; and `icon-entry` is named in the workflow as one that cannot pass on a hosted runner. A reader who sees a red badge is owed the sentence, and a reader who checks the badge should not find the file pointing at a green one that is not there - in either direction.

## The mark

The mark is his eye. Seven drawings, one per state, drawn by him and used exactly as drawn: the pill opens the file and places it, and nothing in the code reshapes, recolours or redraws any of them.

<img src="assets/brand/drishti-tile.png" alt="His tile: the eye on its white ground, the image the pill's header shows" width="96">

That is the tile the pill's header shows, at 36 px. A step row shows the drawing for that row's state, sized on the drawing rather than on the square file it sits in: the file is a 128 px square with the eye in a 122 by 66 band, so a square box drew it at less than the box's own size, and the row's box is the eye's own 44 by 24.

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

The pill's own colours, from `src/drishti/pill/palette.py`, are for the panel around the drawings: cream `#FBF1DE` for text, ink `#1D1B19` for the ground, marigold `#E9A13B` for the live waveform and the running step's countdown, kumkum `#C2402E` for a stopped run. His drawings carry their own colours, and nothing in the code touches them.

## The pill panel

<img src="assets/pill-panel.png" alt="The pill's plan panel at 2x in two states: in flight, with two steps done, one running and one pending, and a step refused, with the refused step's reason on its own line" width="620">

The same code drawing a plan, at 2x, by `render_scaled()` in `src/drishti/pill/draw.py`, from the `PillModel` the tests also build. Top: a plan in flight, two steps acknowledged with their durations, the third running with its countdown, the fourth not started. Bottom: the same plan with the third step refused, so the header reads `Stopped:` in kumkum, the row turns kumkum, and the client's own reason sits on its own line under it. A finished step shows his confirm drawing, the step in flight his plan drawing, a failed step his error drawing, and a step that has not run his hold drawing dimmed. Nothing in the panel was drawn, mocked up or retouched by hand; the timings are the fields the model carries, filled by the script, not a measured run, and the text is DejaVu Sans because the render host has no Segoe UI.

## How a line reaches the screen

<img src="assets/architecture.svg" alt="Drishti end to end: heard, routed, decided, acted, shown, with the module behind each step and how far it is proved" width="100%">

Five columns, one instruction: heard, routed, decided, acted, shown. Every name in it is a file in this tree, and `scripts/architecture_svg.py` checks the tree before it draws a row, so a row whose module is gone drops to "not written" rather than describing a file nobody has. The solid arrow out is a command, the dashed arrow back is the client's acknowledgement, which is what ticks a step in the pill.

Two things in that picture are worth saying in words, because they are the part a reader usually gets wrong:

- **The engine that runs a session by default is ours.** `src/drishti/engine/select.py` is the switch: `resolve()` answers ours for an empty setting, for `ours` and for `default`, and the vendored loop only for the two values a config saved before the rename can still hold (`vendored`, and the upstream project's name, which the switch keeps reading on purpose). The loop is `src/drishti/engine/loop.py`, with `engine/sink.py` and `engine/bridge.py` posting the lines and `engine/session.py` giving it the session's hooks; it is the loop the Windows runner drives. The vendored loop in `src/drishti/server/dispatch.py` still runs when a checkout asks for it by name, and a packaged build ignores the variable and always runs ours. Three routes reach it and no others: a checkout naming it (`DRISHTI_ENGINE=vendored`), an import failure of our session brain (which records why in `engine fallback`), and `drishti run` in `src/drishti/cli.py`, which builds the vendored `Brain` directly for a terminal run. The default moved in `afa4b34` on 2026-12-17, after our engine had driven the packaged client on a real Windows desktop twice with the done check live. A name the switch cannot read runs the default, not the old loop; only a module that cannot be imported falls back to the vendored loop, and `drishti status` then says so in `engine fallback`.
- **The client is what carries a line out.** It acknowledges every line and answers every confirmation; a task whose lines are never acknowledged is a task that never finishes.

## How it decides what to click

It picks a control by its name, not by a pixel. The client reads the window in front of you and sends the brain a table of the controls it found: an id, a role, the name, the value, whether it is enabled, and where it sits in the frame (`src/drishti/client/ax.py`, `src/drishti/structure/elements.py`). The model is shown that table and answers `press #4`. An agent working from a picture clicks whatever is at a coordinate and nothing tells it what it hit; a named control either is in the table or it is not.

Before anything is posted, our engine checks the command against the screen it was written for (`is_stale()` in `src/drishti/engine/bridge.py`). A command that names a control is re-read by the client at the moment it acts, so a control that moved between the frame and the click is still found. A command that aims at a point is checked against the newest frame, and the check is deliberately small: the pixels around the point, not the whole screen, because a clock ticking in a corner does not invalidate a click on a button. A display that changed size invalidates everything, because the whole screen moved.

When the control is not there, the answer is a refusal and not a guess: `element 4 is not in the table this turn was shown`, sent back to the planner as a sentence it can work around. A disabled control is marked disabled in what the model is shown, with the hint that something has to happen first (`src/drishti/expert.py`). The rule the engine is built on is one line in `src/drishti/engine/flight.py`: never aim at something we could not find.

There is no accuracy score for this, and this file will not invent one. What the checks prove is the plumbing: that the reader returns a non-empty table, and that a click written in frame coordinates lands on the screen point that frame corresponds to. The Windows runner above is that second check passing end to end for the first time. Read the click path as designed, built, and run once under a scripted planner, not as a proven agent.

Three promises hold across all of that, and [what Drishti will and will not do](docs/SAFETY.md) states them with the file and the test behind each: a line that spends, sends, deletes or reaches another person asks at every permission level, including an app set to act freely and a run with confirmations turned off, and an unanswered question is a no; a password field is never typed into, whatever the plan says; and two Escape presses stop everything, including a line that is already running. `src/drishti/rails.py` is the index from each promise to the code that keeps it, and `tests/test_rails.py` proves each one by taking the enforcement away and watching the behaviour change.

## Skills, and what it learns

A skill is a folder with a `SKILL.md`: a name, the phrases that select it, and the steps to run. Twenty-five of them ship in `skills/`, and a skill someone imports lands in the data folder and replaces the shipped one by name. When a request matches a skill, the planner is given its steps in order as the plan to follow - not a replay of recorded clicks, because replaying clicks under a request that only resembles the one they were recorded for is how a script types into the wrong window.

Every failed line is also written down: one entry per app, verb and error code, with a count and one line saying what to do instead. A line that fails and succeeds on the retry records that, because the retry is the only evidence about what actually fixes that code. The lessons file keeps the error code and never the client's sentence, since the sentence can carry what was typed. `drishti lessons` prints them, `drishti lessons --forget <app>` drops them, and the prompt says plainly that a lesson is never a reason to skip a confirmation.

The format, the storage, the error-code table and exactly what has been run are in [Skills, and what this machine learns](docs/SKILLS-AND-LEARNING.md).

## The site

<img src="assets/screenshot-site.png" alt="The Drishti site: nav with Compare, Limits, Install from source and GitHub, the hero reading It sees. It does. with the Telugu line under it, and on the right a laptop frame around a Windows desktop with the pill showing a plan" width="820">

[drishti-windows.pages.dev](https://drishti-windows.pages.dev/), captured in a browser. The nav, the hero in English and Telugu, the two buttons, the two check lines under them, and on the right the laptop frame the site uses for a Windows desktop with the pill running a plan; the site's own caption under that frame says the desktop is a Windows CI runner, not a mock-up. Along the bottom, the four claims the site leads with: Windows Native, Voice First, Named Controls, Speech.

## How it compares

Fifteen other open desktop agents were read for this, project by project, each cell carrying its source. This is the short version, and the last column is the one that matters.

| Axis | Here | The other fifteen | Where we are behind |
|---|---|---|---|
| **Trust** | A step counts only when the gate saw the screen change; typing is checked against the field; a readable mismatch can trigger a retry, an unreadable field never does. When the gate cannot read the frame it has no verdict to give, so the task does not count as done - proved on a real Windows desktop, `windows-session` run 51560081247: the check answered `moved=None state=no-newer-frame` and neither task was marked done. A client that sends bytes that are not a picture is refused at ingest (`bad_event`), so the check sees no newer frame and says so; the "I could not read the screen" wording belongs to the ring failing inside the window, which is a defect path and not something a client can produce | DeskDive has a local Confirm gate that MCP cannot bypass; another asks before what cannot be undone | None of them publishes a step count verified this way - and neither do we for a model-driven run, only for a scripted one |
| **Undo** | `drishti undo` takes back the last line typed, one backspace per character, reading the field before the first press and after each one | Nothing in the fifteen has an undo command | Ours refuses clicks, key presses, drags, scrolls and opens, and says why. It can only take back typing |
| **Platform** | Windows and Linux ship: capture, input, the accessibility tree and click-by-name, proved on a real X server - the installed tarball clicks Save in gedit and the file on disk changes. Windows adds the installer, the pill and the hotkey | DeskDive, localdive, open-skydive and opensky claim all three systems; the project this one came from ships macOS on Apple silicon | The voice loop is not wired into the client on Linux yet, and per-monitor scale is not expressible on X11 at all. macOS runs the suite on a runner and has code for the screen but no input path |
| **First run** | `--practice` opens a canvas inside our own window: no key, no network, no permission, and nothing on your desktop is touched | Most of the fifteen need a model key or a paid plan before anything happens; localdive is fully local | A real task still needs a key. Practice is the one-command path, and it is not a task |
| **Measured** | Latency, speech and a 45-row scorecard, each row carrying its run id | - | Our own benchmark score stays in a private run, and there is no accuracy figure for the planner at all |

Two of these are the ones to read twice: the platform row and the last one. A project that lists only its wins is not comparing, it is advertising.

## Install

`drishti-client.exe` is the client: it is the window, and it needs a brain to talk to. With nothing listening on loopback it now starts the brain that shipped in the same folder, waits for it to listen, and stops it on exit; `--no-spawn` turns that off, and a brain that is already running is used and never touched. That path is tested against a stand-in brain on Linux and has not yet run from a packaged Windows build. With no brain beside it, the client still exits 4 with `the brain did not answer ...`, so a lone exe says why instead of opening a window onto nothing.

### From a terminal, in one line

```
irm https://raw.githubusercontent.com/Samrudh2006/drishti/main/scripts/install/install.ps1 | iex
```

It reads the newest release's asset list, downloads the installer and the `.sha256`
published beside it, and runs it only if the two digests agree - it stops and says so
when they do not, when the release publishes no digest, when there is no network, and
when it is not being run on Windows. It needs no administrator and no winget. Read it
first: `scripts/install/install.ps1` is the file that line fetches, at the same branch.
Linux has the same thing,
`curl -fsSL https://raw.githubusercontent.com/Samrudh2006/drishti/main/scripts/install/install.sh | sh`,
which stops with one sentence until a release publishes the Linux tarball.

`winget install --id Samrudh2006.Drishti` does not work yet: the manifest is in review at
[microsoft/winget-pkgs#510045](https://github.com/microsoft/winget-pkgs/pull/510045), and
winget availability depends on that review rather than on anything here. [`docs/INSTALL.md`](docs/INSTALL.md)
is the whole page: both scripts, what each refuses, winget's status, and the by-hand path.

### From a checkout, for contributors

The installer above is the way a person installs this. A contributor who wants to run the tree rather than the installer does five steps, in this order:

1. Windows and Python 3.11 or newer. If you do not have it:

   ```
   winget install -e --id Python.Python.3.12
   ```

2. `install.bat`. It creates `.venv` and installs the package and the speech library, then reads the newest release's asset list and takes the `*-setup.exe` name from it. The name is read rather than written into the script, so a release cut differently cannot leave a dead link behind. It downloads that file with the published `.sha256` beside it, refuses it unless the two agree, and runs it silently, so the automated path installs the same installer a person would run by hand. No tag is written in the script, so a new release needs no edit here.

3. A model: `OPENROUTER_API_KEY` in the environment, or Ollama if nothing should leave the machine. With neither, typing and the file tools still work and a task that needs a model fails with a sentence naming what is missing.

4. `app.bat` (or `python -m drishti app`) opens **Drishti Studio** — a unified desktop window with a Live/Dry-Run toggle, voice mic button, 1-click Undo, live screen preview, and model/key setup. (`run.bat` starts the separate brain on port 8765 and launches the client in dry run.)

5. To let it click instead of only pointing, toggle **LIVE** in Drishti Studio or start the client with `--mode background` rather than the default dry run.

Steps 1 to 4 are what makes a run happen; step 5 changes what the run does. The page's install section lists the same steps, with one more for asking for a document instead of a click.

On Linux there is nothing to build. Download `drishti-<version>-linux-x86_64.tar.gz`
and its `.sha256` from the releases page and run its installer - note that no release
carries a Linux tarball yet, so the first one that does is the first where this works:

```
tar xzf drishti-<version>-linux-x86_64.tar.gz
cd drishti-<version>-linux-x86_64
./install.sh
```

It needs Python 3.11 or newer and says the exact command for your distribution if
there is none. It installs into your home directory only - a private environment in
`~/.local/share/drishti`, `drishti` and `drishti-client` in `~/.local/bin`, and a
desktop entry and icon in `~/.local/share` - and then runs `drishti first-run`, which
lists every piece this machine has and names the command for anything missing.
`drishti-client --click-name Save` reads the focused window, finds the control called
Save, clicks its centre and prints what it hit; it needs no model. A source install
has the same command as `python -m drishti.client --click-name Save`. `docs/LINUX.md`
has the whole page, including what is not there yet: the voice loop is not wired into
the client on Linux, and input is refused on Wayland.

#### Linux, from a checkout

Until a release carries the Linux tarball, three commands install the same thing from
the tree. They need Python 3.11 or newer: Ubuntu 22.04's `python3` is 3.10, and
`pip install -e .` on it stops with `No matching distribution found for
starlette==1.10.0`, which names a package and not the interpreter.

```
python3.12 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/python -m drishti.client --click-name Save
```

The last line is the first task and needs no model and no key: it reads the focused
window's accessibility tree, clicks the control called Save and prints which element
it hit. It needs a display session with the accessibility bus running
(`libglib2.0-bin`, `at-spi2-core`); `drishti first-run` names anything missing.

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

Every number below was measured by this repository, and every row names the file, the run or the command it came from, so any of them can be checked or run again. Where there is no number, the row says **not measured** and says what would produce one. Nothing here is an estimate.

### How much of it is ours

| What | Number | Where it comes from |
|---|---|---|
| Our Python, under `src/drishti` | 77,536 lines in 310 files | `python scripts/engine_ratio.py` at `7028e21`, 19 December 2026; blank lines and whole-line comments excluded |
| Code the product imports from upstream | 0 lines | the same run: `src/vendored` no longer exists, its last module left in `ea8d4b5` |
| Rust under `clients/`: the protocol crate is ours, the rest is reference | 4,489 lines in 16 files ours; 14,425 lines in 56 files reference | `python scripts/engine_ratio.py` at the protocol phase, blank lines and whole-line comments excluded; `docs/ATTRIBUTION.md` names every file under `clients/` that differs from upstream, and the files it does not name are unchanged |

Three numbers and no percentage: one figure would fold code we import and code we only read into the same word. At `7028e21`: 77,536 lines of ours in 310 files, 0 lines imported from upstream, 4,489 lines of Rust that is ours in `clients/protocol`, and 14,425 lines of Rust in 56 files kept for reference and not part of the product. At the `v0.1.0` tag the first row read 37,206 and 13,273; at `e48ae84` it read 71,896 in 286 files with 13,428 lines of Rust in 59 files, when every file under `clients/` was still upstream's. Since the protocol phase `clients/protocol` is ours and the script counts its Rust under ours.

### The gates

| Gate | State | Where it comes from |
|---|---|---|
| `mypy --strict src/drishti` | 0 errors in 289 files | `docs/SCORECARD.md` B3, at `ea2bda1` |
| `pytest`, Linux 3.11, Linux 3.12 and Windows | 7,296 tests collected in 476 files | `docs/SCORECARD.md` D1, `pytest --collect-only -q` at `4777288` |
| Coverage floor | 80% enforced, 82.52% measured | `.github/workflows/ci.yml`; `docs/SCORECARD.md` B2, `ci` run 50117975875 at `5a217dd` |
| The badges above | live | they show the run at the commit you are reading, which is why this file does not print a pass count it would have to keep true |

### Latency

<img src="assets/charts/latency.svg" alt="Bar chart: click 81.4 ms at p50 and 94.9 ms at p95, and capture to plan 46.7 ms and 78.7 ms, on a Windows CI runner" width="820">

| what | p50 | p95 | n |
|---|---|---|---|
| click | 81.4 ms | 94.9 ms | 30 |
| type | not measured on this build | - | - |
| capture to plan | 46.7 ms | 78.7 ms | 10 |
| by-name targeting | 20 of 20 | - | 20 |

Printed by `scripts/ci/measure_latency.py` in `.github/workflows/latency.yml`, run `latency` #5 (50209018274) at `da6dc6c`, on a GitHub-hosted `windows-latest` runner: Windows-10-10.0.26100-SP0, 4 cores, 16378 MB RAM, 1024x768 at 100% scaling, provider scripted and every socket loopback. `docs/MEASURED.md` carries the same numbers split into their parts and the sample sizes.

**The typing row is withdrawn.** Run #5 measured 156.2 ms on a build whose two fixed waits had become polls, and that change is not in this tree: `type_text()` in `src/drishti/client/win_input.py` types the line and then sleeps a fixed interval. The figure was real and its run is still in `docs/MEASURED.md`, but it no longer describes a build anyone can check out, so it is not printed here as if it did. Re-running the latency job against this commit is what puts it back.

What each of them spans, because a latency figure without its span means nothing:

- **click** is the whole wait a person has when they say "click Save": read the foreground window's UI Automation tree, match the name, send the click, read the pointer back within 8 px of the control's centre. 80.9 ms of it is the read and the match; the click itself is 0.4 ms. It is mostly looking.
- **type** was one 38-character line into Notepad: bring the window forward and put the pointer in it (104.6 ms), send the line as unicode key events and wait for the field to hold them (51.8 ms), read the field back and compare (0.1 ms). Those parts belong to the withdrawn figure above and are kept as the record of what it covered, not as a claim about this build.
- **capture to plan** is one screen capture, one frame and one instruction over loopback, and the first command arriving back at the client. The provider is scripted, so it contains no model inference at all: it is the floor, not the number a person sees with a model.
- **by-name targeting** is 20 clicks issued by name at 20 distinct controls in one window, with deliberate near-duplicates ("Save", "Save as", "Save all", "Save and close"; "Settings" and "Advanced settings"; "Accept all" on both a button and a label). The named control has to run its own handler, which appends its own name to a file. Three names that match nothing must click nothing, and did. It measures the reader, the matcher and the click, not a model.

The machine is a shared CI runner, named above, not a laptop: the click figure has read 73.6, 77.2, 81.4 and 124.6 ms on four instances of the same image, and the CPU is the difference. These are not a claim about your machine.

### Speech

<img src="assets/charts/wer.svg" alt="Bar chart of word error rate on 30 pinned clips: English with whisper-small 7.69%, Hindi with Swanada 9.51%, Telugu with Swanada 11.39%, Hindi with whisper-small 40.62%" width="820">

FLEURS read sentences, 16 kHz, CPU-only int8, one thread, the clips pinned by SHA-256 in `evals/stt/manifest.json`. Corpus-level: edits summed over reference units before the ratio is taken.

| Language | Engine | Clips | WER | CER |
|---|---|---|---|---|
| Telugu `te_in` | Swanada, on-device | 30 | 11.39% | 0.0663 |
| Hindi `hi_in` | Swanada, on-device | 30 | 9.51% | 0.0524 |
| Hindi `hi_in` | whisper-small int8 | 30 | 40.62% | 0.2893 |
| English `en_us` | whisper-small int8 | 30 | 7.69% | 0.0364 |

On 30 clips a WER near 7% carries roughly plus or minus 4 points, so these are the same order of figure as the earlier unpinned sample and not a contradiction of it: the difference is that these can be re-run. `evals/stt/RESULTS.md` holds the per-clip rows and the harness; the earlier numbers this file used to quote (6.8%, 6.9%, 37.6%) came from unpinned clips and are withdrawn there.

Telugu on spontaneous 8 kHz telephone-band conversation, from the open CoSTA Telugu-English set (405 clips, 1.77 hours, 27,923 reference words), same model:

| Scoring | WER | CER |
|---|---|---|
| strict, English words scored as written in the reference | 55.05% | 0.5644 |
| script-normalised, English spellings transliterated into the script the model writes | 42.68% | 0.3159 |

On the clips with almost no English the script-normalised figure is 32.10%. The distance between 11.39% and 32% is the condition, not the model: 8 kHz telephone audio and spontaneous speech are a harder test than read sentences, and the 11.39% figure should never be quoted without that sentence next to it. **Commands are not measured yet**; a 120-clip Tenglish command set is being recorded for that rung, and until it exists there is no command accuracy for this project to claim.

### The scorecard

`docs/SCORECARD.md` measures 45 things against the live repository, each with the command or run behind it, and each row is a pass, a part, a fail or **unmeasured**. Counted from that file row by row on 19 December 2026: 45 rows, 36 pass, 4 part, 2 fail and 3 unmeasured. The two failures are `ci` on main, which is red on Windows while the three Linux jobs and `macos` pass, and `ruff format`, where 267 files under `src` and `tests` would be reformatted at `7028e21` on ruff 0.17.7 and nothing in CI checks it. The four parts are the OpenSSF score at 5.5, 16 to 35 minutes of workflow per push, the error sentences a person can act on, and capture-to-plan latency. The three that are not measured are a suite runtime, a flake count and a mutation run, each of which needs a full run of the suite or a tool this pass did not have, and a number invented for them would be worse than the gap.

The benchmark in `evals/` is 20 fixed desktop tasks against a scripted provider and a bounded desktop substitute, offline, with no model. It scores the harness and the routing, not a model and not a desktop, so its score stays in the private run and is not printed here.

### Reproduce any of it

| To see | Run |
|---|---|
| the line counts | `python scripts/engine_ratio.py` |
| the four latencies | `python scripts/ci/measure_latency.py --out latency.json`, on Windows |
| the speech tables | `python evals/stt/bench.py` with the clips `evals/stt/fetch_fleurs.py` pins |
| the 45 metrics | the commands in each row of `docs/SCORECARD.md` |
| the charts above | `python scripts/readme_charts.py`, which reads those two records and draws them |
| the whole gate | `make ci` |

### Not measured at all

- **Model latency.** No number here contains a model call: every plan in the latency run is scripted.
- **A run on a laptop.** Every Windows figure is from a shared CI runner at 1024x768 and 100% scaling. Nothing has measured 150% scaling.
- **A hand-driven session that finished a task.** On 20 December 2026 a person drove the installed v0.1.9 client on a Windows laptop, and both Notepad requests stopped at the Ollama provider after about 60.8 to 60.9 seconds with zero commands issued (`docs/hand-drive.md`); a second session that day ran the first-run harness and the element probes, and five of its seven checks failed (`docs/real-laptop-evidence.md`). No task has been completed by hand, and the v0.2.0 installer has not been driven by hand at all.
- **Microphone speech.** The recogniser is measured on recorded clips; the live path has not met a microphone in this build.
- **Click accuracy under a model.** By-name targeting is 20 of 20 with a scripted planner. There is no accuracy score for the planner, and this file will not invent one.

## What it does not do yet

- It has not been driven by hand to a finished task on a real Windows machine. The two sessions on a laptop on 20 December 2026 are what exists, and both stopped short: one at the model provider, one at five failing checks.
- The picture at the top is cropped, and the crop is honest about why: in that build the typed line came out doubled, `drishti click checkdrishti click check`, which is the typing defect 0.1.8 fixes. The whole capture is `assets/screenshot-windows.png` if you want to see it. The client job runs on every release, so the next clean capture replaces the crop with the full frame.
- A confirmation has not been answered by a person in this build. On a runner the line is refused rather than clicked.
- The pill is painted in `drishti talk`, which needs a Windows desktop and has not run on one. The pill's window itself has run there, in the `pill-clock` job (`docs/WINDOWS.md`); what has not is a session painting it. The `serve` path that `run.bat` starts feeds the panel from the session now (`tests/test_session_pill.py`), and what has still never happened is a session painting one on a real desktop.
- The installer is not code-signed, so Windows warns on the first run. Otherwise it is ours and it works: `packaging/drishti-installer.iss` builds the setup exe (this release: `Drishti-0.3.4-setup.exe`), and `windows-installer.yml` installed, launched and uninstalled it on a runner at `4777288`.
- Voice has not met a microphone in this build.
- Telugu first is the aim, and it now has a recogniser of its own: the on-device Swanada tier in `src/drishti/voice/` (MIT, 186 MB of weights per language, fetched on first use, no key) takes Telugu and Hindi by default, and English stays on whisper. The three languages measured on the same 30 pinned FLEURS clips each read 11.39% (Telugu), 9.51% (Hindi) and 7.69% (English) word error rate, and on 8 kHz spontaneous conversation Telugu reads 42.68% script-normalised: the tables, the conditions and the harness are in [the speech section](#speech) above and in `evals/stt/`. Commands are not measured yet. This file used to say that no open Tenglish corpus existed; it does (CoSTA, IIT Bombay, COLING 2025), and it is worse than the FLEURS number, so both are written down rather than only the better one. The hosted model is still what the downloaded exe answers with by default, even though its brain can run the on-device recogniser: speech is local in 0.1.9, the planning model is not.
- The on-device recogniser is in the published installer, and has been since v0.1.4: that build's brain was Python 3.13 with the `local-stt` extra, and its release records the frozen exe hearing a Telugu clip at `b73ed6a`. v0.1.9's brain is Python 3.13 with `local-stt` and `voice`; v0.1.3's brain was Python 3.11 and sent speech to the hosted model. In a source install the `local-stt` extra builds it and `drishti speech-model` works:
- A reply can be stopped, and a stop is a pause rather than a discard. The protocol carries `voice_stop` and `voice_start` beside `voice_out` (kinds 4 and 5); the brain sends the stop the moment it stops speaking; the client holds the reply in a bounded queue (`src/drishti/client/voiceout.py`), keeps what arrives while it is paused instead of playing it, and plays what it held, in order, when the next reply starts (`tests/test_client_voiceout.py`). **What a resume recovers is only the audio that was already generated**, which is a fraction of the reply: the brain cancels its speech on a stop, so the rest was never synthesized and there is nothing to play. Those words stay on screen as text, and a reply is not spoken whole again. Real words still stop the voice, cancel the model's turn where the provider allows it, and become the next instruction. Nothing here has been heard through a speaker: the playing sink is behind the voice extra and a device, and the sink is the only difference between a runner and a laptop.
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
