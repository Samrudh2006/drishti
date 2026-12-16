# Drishti

A local screen-and-voice agent for Windows: you talk or type, it sees the screen
and clicks, types and navigates for you, and it builds files directly when the
result is a file rather than an app state.

- Engine: freefall, vendored at `027b9aa6bb` (MIT, `LICENSE-freefall`, `NOTICE`).
- Our layer: `src/drishti` - task splitter and queue, file builder, speech
  backends, changed-rect algorithm, free-model list, indicator, harness, CLI.
- Install and run: `WINDOWS.md`.
- Own-client plan: `docs/OWN-WINDOWS-CLIENT.md`.

## Install

Run `install.bat` from `WINDOWS.md`. It verifies the client MSI's SHA-256 before
installing it.

The client binary is unsigned and comes from another project's release page, so Windows may show a SmartScreen warning; `install.bat` pins its SHA-256, so only that exact build installs. That sentence goes away when our own client replaces it, which is the plan in `docs/OWN-WINDOWS-CLIENT.md`.

## How much of the engine is ours

The engine is being replaced feature by feature, so the number that matters is a
counted ratio, not a claim. As of the last commit: **14,362 lines ours, 32,885 lines
vendored, 30.4% ours** (Python and Rust source, blank and comment lines excluded).
`python scripts/engine_ratio.py` recounts it; `docs/ENGINE-RATIO.md` carries the same
numbers and a test fails if the document and the tree disagree.

Our code is licensed under `LICENSE-DRISHTI` (MIT, Copyright (c) 2026 Dwivedula
Samrudh). The root `LICENSE` is freefall's and covers only the vendored tree. `NOTICE`
records every vendored file we have patched, with what changed.

## The rewrite

The engine is freefall's, and it is being replaced feature by feature. The rules, the
current status of each module and what "not live" means are in `docs/REWRITE.md`.
Today, Drishti is a layer on freefall: three modules of our own engine are written and
parity-checked against the vendored ones, and none of them is live yet.

## CREDITS

The code in `src/drishti` is ours. Where an idea came from another project, it is
credited here and nowhere else; nothing was copied or line-for-line ported.

- **freefall** (MIT) - the vendored engine, and the idea of a task store with one
  active task and a queue behind it.
- **cua** (MIT) - the idea of excluding an overlay from capture, and of a
  background/foreground delivery contract.
- **Windows-Use** (MIT) - the idea of a control-type to UIA-pattern vocabulary
  with a cached tree.
- **wr-web/openskydive** (Apache-2.0) - the idea of a low-level mouse hook that
  tells a real click from injected input.
- **EschatiaLabs/localdive** (Apache-2.0) - the idea of choosing among a short
  list of labelled actions by reading first-token logprobs instead of generating
  a plan.
- **UI-TARS** (Apache-2.0) - the normalised 0-1000 action schema used as a
  reference point.
- **microsoft/CUAWright** (MIT) - the idea that a job worth repeating leaves behind a
  runnable script, not a transcript of clicks.
- **microsoft/Hybrid-Computer-Use** (MIT) - the idea of ordering programmatic,
  semantic and visual interfaces as tiers, with the programmatic one per app.
- **pipecat** (BSD-2-Clause) - the idea of timestamped frames, so latency is
  attributed to a stage instead of measured at the end, and of barge-in as a cancel.
- **livekit/agents** (Apache-2.0) - the idea of preemptive generation that stops
  short of acting, and of recovering when an interruption was only noise.

See `docs/RESEARCH-NOTES.md` for what each project does, what was taken and what was
left, with licences checked on the project's own page.

No GPL or AGPL code, tables or constants are used anywhere in this tree.

## What is proven, and where

| Piece | How it was checked | Where |
|---|---|---|
| Task queue: one utterance becomes several tasks, run in order | `tests/test_scheduler.py` against the engine's real TaskStore | Linux, passing |
| Live session: both tasks run over the protocol | `tests/test_harness_protocol.py` - real brain, real WebSocket, no stubs except the model | Linux, passing |
| Several instructions given at once run in order, end to end | `tests/test_engine_multi_task.py` - real brain, our engine, store, gate and sink over the protocol | Linux, passing |
| One failing instruction does not take the others down | `tests/test_engine_multi_task.py` | Linux, passing |
| Stop ends the running task and leaves the queue queued | `tests/test_engine_multi_task.py` | Linux, passing |
| A file task is written, not clicked out on screen | `tests/test_engine_direct_tools.py` - real session, a .docx on disk, zero commands sent | Linux, passing |
| An existing file is edited with the real diff and an undo copy | `tests/test_codetool.py`; a live session in `tests/test_engine_direct_tools.py` | Linux, passing |
| The replacement for a described change is written by the model and checked the same way | `tests/test_engine_direct_tools.py` with the scripted provider | Linux, passing |
| A plan is shown before the first acting line, and nothing acts until the go | `tests/test_engine_plan.py`, `tests/test_engine_plan_preview.py` - a real session: zero lines before the go, one after, a no and a stop send nothing | Linux, passing |
| The pill's running step and tick come from the task's own lines and acks | `tests/test_pill_feed.py` | Linux, passing |
| The pill sits above the taskbar, not on it | `tests/test_pill.py`, work area arithmetic | Linux, passing |
| The pill paints at all on a real desktop | `tests/test_pill.py` through the ctypes seam | **never run on Windows** - the first capture came back unpainted |
| File builder: pptx, docx, png, gif, mp4 | `tests/test_deliver.py`, files opened back and inspected | Linux, passing |
| The engine builds a file instead of driving an app for it | `tests/test_engine_direct_tools.py` - a real session writes the .docx and sends no commands | Linux, passing |
| Speech backends, free-model list, indicator, changed rect | unit tests | Linux, passing |
| Input structs and the pixel-to-absolute mapping | `tests/test_geometry.py`, `tests/test_windows_client.py` (platform-free part) | Linux, passing |
| Element vocabulary: numbered lines, action syntax, refusals | `tests/test_structure_elements.py`, `tests/test_structure_cli.py` | Linux, passing |
| Browser resolver: real headless Chromium, DOM read, click and type through CDP | `tests/test_browser_cdp.py` - launches Chrome, no mocks | Linux, passing |
| A click does not move the user's keyboard focus | `tests/test_focus_x11.py` on Xvfb, measured with `xdotool getwindowfocus` | Linux, passing |
| Recorder: a click becomes a named element, not a point; replay.json round trip | `tests/test_recorder.py`; `drishti record --events --tree` | Linux, passing |
| Skills in `do`: match, replay fixed steps, ask the model only at a gap | `tests/test_skillrun.py`, including a replay on real headless Chrome | Linux, passing |
| Intent gate: questions, asides and dictation are never acted on | `tests/test_intent.py` over `evals/tenglish_questions.json`, its own CI step | Linux, passing |
| Sheets are real workbooks | `tests/test_capability_routing.py` builds an .xlsx and reads it back with openpyxl | Linux, passing |
| Two lanes: a slow action never holds up the microphone | `tests/test_lanes.py` with a blocked action and live audio | Linux, passing |
| Camera: never automatic, visible while on, off when the task ends | `tests/test_vision.py` with a synthetic device; `docs/CAMERA.md` | Linux, passing |
| A camera skill asks once in the user's language instead of opening the lens | `tests/test_skillrun.py` | Linux, passing |
| App launcher: open anything installed, by the name it matched | `tests/test_launcher.py` against a synthetic index | Linux, passing |
| Scanning the real Start Menu and App Paths registry | `launcher.scan_windows` | **never run** - needs Windows |
| Media commands understood in Telugu, Tenglish, Hindi and English | `tests/test_media.py`, 26 sentences from `evals/tenglish_questions.json` | Linux, passing |
| Play/pause press arithmetic that never toggles the wrong way | `tests/test_media.py` | Linux, passing |
| "Play <track>" confirms from the session reader, or says what is playing | `tests/test_media.py` with a scripted session | Linux, passing |
| Reading the real now-playing state (SMTC) | `media.WindowsSession` | **never run** - needs Windows |
| Sending real media keys with nothing focused | `media.WindowsTransport` | **never run** - needs Windows |
| Inbox triage: what needs an answer and why, and a draft that cannot send | `tests/test_inbox.py` | Linux, passing |
| Expert mode: 16 recognised errors, and "I do not recognise this" for the rest | `tests/test_expert.py` | Linux, passing |
| Drawing on the overlay: shapes resolved from the tree, ink rendered and inspected | `tests/test_annotate.py`, `docs/drishti-annotation-preview.png` | Linux, passing |
| Video editor: cut, join, captions and vertical, run on real ffmpeg and probed back | `tests/test_video.py` | Linux, passing |
| Self-repair: another route, a verified retry, and a correction it makes unasked | `tests/test_repair.py` | Linux, passing |
| Mistake journal: the route that worked is tried first next time | `tests/test_journal.py` | Linux, passing |
| Importing an outside skill folder, with its scripts | `tests/test_skill_pack.py`, `docs/SKILL-FORMAT.md` | Linux, passing |
| Barge-in cancels speech, noise resumes the sentence, preemptive plans never act early | `tests/test_turns.py` | Linux, passing |
| A draft skill runs step by step in review, and is accepted only after a full run | `tests/test_drafts.py` | Linux, passing |
| Drafting a skill from a real page's structure, with elements named and values as gaps | `tests/test_drafting.py`, `drishti draft` | Linux, passing |
| A skill's replay becomes a run.py that really runs, and stops when an element is missing | `tests/test_scripts.py`, `drishti script` | Linux, passing |
| Our engine's line parser agrees with the vendored one on a 58-line corpus, including every drawing verb the planner prompt offers | `tests/test_engine_parity.py` | Linux, passing |
| Our change gate agrees with the vendored rule on a frame matrix | `tests/test_engine_gate.py` | Linux, passing |
| Our core loop: budget, stop conditions, verification, and a scripted turn | `tests/test_engine_loop.py` | Linux, passing |
| The same session through both loops, compared action by action | `tests/test_engine_vendored_parity.py` | Linux, passing |
| Our engine behind the vendored constructor and result shape | `tests/test_engine_adapter.py` | Linux, passing |
| The engine selection point, with the missing hooks named | `tests/test_engine_select.py` | Linux, passing |
| The client command protocol: ids, stop checks, staleness, acknowledgements | `tests/test_engine_wire.py` | Linux, passing |
| Our engine with a session's hooks: app in front, target app, stop, command ids | `tests/test_engine_session.py` | Linux, passing |
| The engine choice from the environment, and a factory that builds either engine | `tests/test_engine_select.py` | Linux, passing |
| Guide mode refuses acting lines, and drawing stops at the limit | `tests/test_engine_policy.py` | Linux, passing |
| Per line: a stale target retries once, a refusal stops with the client's words | `tests/test_engine_recover.py`, `tests/test_engine_session.py` | Linux, passing |
| The overlay aims at the target before a line runs, and never at a guess | `tests/test_engine_flight.py` | Linux, passing |
| Element lines reach the client as element commands, with the element and the text | `tests/test_engine_adapter.py` | Linux, passing |
| Overlay shapes reach the client with the arguments each shape needs | `tests/test_engine_adapter.py` | Linux, passing |
| Our task store answers the same as the vendored one for the same calls | `tests/test_engine_tasks.py` | Linux, passing |
| The pill's error state says its reason exactly once | `tests/test_pill.py`, looked at | Linux, passing |
| The Windows icon carries every size, with the drawn 16, 24, 32 and 48 kept as drawn | `tests/test_make_icons.py`, `tests/test_brand_icon.py`, `docs/BRAND.md` | Linux, passing, looked at |
| Our engine loop runs a scripted scenario from the command line and prints its trace | `tests/test_engine_cli.py`, `drishti engine` | Linux, passing |
| Typing: route choice, focus verified, read-back mismatch retyped | `tests/test_typing.py` | Linux, passing |
| Typing into a real page: ASCII, Telugu and an emoji exact through both routes | `tests/test_typing_cdp.py` | Linux, passing |
| Typing speeds by route (705-596250 chars/s depending on route) | `docs/TYPING.md`, measured in headless Chrome | measured |
| Real Windows keystrokes into a native app, and UIA value read-back | `typing` + `structure.uia_win` | **never run** - needs Windows |
| A real camera frame (ffmpeg / opencv backends) | - | **never run** - no lens on the build box |
| Session rollover carries the queue, driven by the action lane | `tests/test_live.py`, `tests/test_lanes.py` | Linux, passing |
| Capability routing: a document, sheet, deck or code never touches a screen | `tests/test_capability_routing.py`, including a Docs request with zero screen calls | Linux, passing |
| Recording from a live input hook on a desktop | - | **never run** - needs Windows |
| Listening pill: states, live waveform, living mark, geometry | `tests/test_pill.py`; design preview in `docs/drishti-pill-design-preview.png` | Linux, passing |
| Pill colour: every colour from the brand palette, with contrast ratios | `tests/test_pill.py` (palette and contrast tests) | Linux, passing |
| Microphone pump: one read feeding the waveform and the transcriber | `tests/test_voice_mic.py` with scripted audio | Linux, passing |
| The whole loop: hold, talk, transcript shown, then tasks run | `tests/test_live.py` with scripted audio and a fake runner | Linux, passing |
| The talk chord Ctrl+Alt+Space, and ignoring our own injected keys | `tests/test_hotkey.py`; `KeyboardHook` with fake DLLs | Linux, passing |
| Readiness: which of the six pieces this machine has | `drishti live --check`, `tests/test_live_cli.py` | Linux, passing |
| First run: what is missing, what can be installed, what is manual | `drishti first-run [--fix]`, `tests/test_firstrun.py` | Linux, passing |
| Assembling the real loop from its pieces | `tests/test_session_build.py` with injected pieces | Linux, passing |
| The real loop running on a live desktop | `session_build.run_real`, unexecuted | **never run** - needs Windows and a microphone |
| A real low-level keyboard hook on a live desktop | - | **never run** - needs Windows |
| The pill on a real desktop: layered window, click-through, capture exclusion | `tests/test_pill.py` with fake DLLs; `SetForegroundWindow` asserted never called | **never run** - needs Windows |
| UIA reader: walk order, caps, role mapping, value reading, JSON dump | `tests/test_structure_uia.py` with fake controls | Linux, passing |
| Streaming speech: VAD, pre-roll, hangover, partials, finals | `tests/test_voice_stream.py` on synthesised audio | Linux, passing |
| Speech recognition itself (whisper/sherpa/command) | measured earlier: `small` handles English, Hindi and Tenglish, not Telugu alone | Linux, measured |
| A real UI Automation read of a live window | - | **never run** - needs a Windows desktop |
| Capture ladder: order, fallback, dead-frame check, re-probe | `tests/test_capture_ladder.py`; cost measured at 1.48 ms per 1920x1080 frame | Linux, passing |
| Capture rungs: the ctypes call sequence and DIB plumbing | `tests/test_win_capture.py` with fake DLLs; `drishti capture-probe` on a box with no screen | Linux, passing |
| The real PrintWindow / BitBlt / DXGI calls on a live desktop | - | **never run** - the CI windows job runs it |
| DPI awareness, virtual desktop, SendInput on a real desktop | `tests/test_windows_client.py`, marked `windows` | **never run** - the CI windows job runs it |
| The Windows client end to end: MSI install, handshake, capture, clicks | - | **never run anywhere** |
| PyInstaller build and installer signing | `packaging/drishti.spec`, `packaging/SIGNING.md` | **never run** |
| Model latency and per-step timings | - | needs his machine: `python -m freefall bench capture` |
| The page's frames: a real desktop, a real Notepad, the plan and the queue on the pill | `scripts/ci/windows_page_shots.py`, `docs/PAGE-FRAMES.md`; content checked by `tests/test_page_hero.py` | **never run here** - the CI windows job takes them |

Anything in the last five rows is labelled unexecuted wherever it is mentioned.
`run.bat` starts in `--mode dry-run` for that reason, and `drishti doctor`
reports each piece separately instead of a single pass.

## Checks

```
pytest -q                                   # 971 passed, 11 skipped (windows-marked)
ruff check src/drishti tests                # clean
mypy --strict src/drishti                   # clean, 75 files
pytest --cov=drishti --cov-fail-under=80    # 86.91% at the time of writing
```

CI runs all four on ubuntu (3.11 and 3.12) and the suite on windows-latest,
where the `windows`-marked tests execute. The coverage floor only goes up.
