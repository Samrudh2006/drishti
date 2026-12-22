# The first hand-run

The shortest ordered path from a clean Windows machine to "I said a sentence and it
clicked the right control". Every step says what it needs and, where a person has to
decide something, what the safe default is.

Run `python scripts/handrun_check.py` before you start. It lists what is missing and,
on a machine that is not Windows, says plainly which pieces it could only assume.

## Before you start: what you need

- Windows 10 or 11, one screen, 100% or 125% scaling.
- Python 3.11 or newer on PATH (`winget install -e --id Python.Python.3.12`).
- A model API key. The shipped default provider is `openrouter:google/gemini-3.1-flash-lite`,
  so the safe default is an `OPENROUTER_API_KEY`.
- A speech key for the shipped recogniser, `openai:gpt-4o-mini-transcribe`, so
  `OPENAI_API_KEY`. Speech is optional for the first run: typing works without it.

## The steps

1. **Unzip and install.** In the unzipped folder run `install.bat`. It creates `.venv`,
   installs the package, installs `faster-whisper`, and installs our Windows client,
   `drishti-client`, checked against its published SHA-256 before use. If it says the
   client is missing afterwards, the client install failed: run the installer by hand
   and then `install.bat` again.

2. **Set the keys** in the same window you will start it from:
   `set OPENROUTER_API_KEY=...` and, if you want voice, `set OPENAI_API_KEY=...`.
   Decision: the provider. Safe default: leave the shipped one and use its key.

3. **Allow the microphone**, if you want voice: Settings > Privacy > Microphone >
   let desktop apps use it. Typing needs none of this.

4. **Start it in dry run.** Run `run.bat`. It starts the brain on port 8765 and the
   client in `--mode dry-run`: it looks and plans, it does not click. Decision: which
   engine. Safe default: leave it unset - our engine has been the default since
   `afa4b34` (2026-12-17), and it is the loop the Windows runner drives.
   `set DRISHTI_ENGINE=vendored` runs the old loop instead, which is worth one run if
   you want to compare them.

5. **Type one instruction**, in the client window: `open Notepad`. Watch three things:
   the pill appears at the top centre of the work area, `theme.margin_top` below the
   top edge of the screen's usable area (below the taskbar when the taskbar is at the
   top), the plan appears with its steps, and the log shows a line reaching the
   client. In dry run nothing is clicked - that is the point of this run.

6. **Let it act.** Close the client, run `run.bat` again, then start it with
   `drishti-client --url ws://127.0.0.1:8765/v1/session --mode background`, and
   type `open Notepad` again. The first time it acts on your machine, keep the window
   small and watch it.

7. **Say one sentence.** Hold the push-to-talk key, say `open Notepad`, release. The
   pill should show what it heard before anything runs. Decision: nothing - if the
   transcript is wrong, say it again; nothing has been acted on.

8. **Stop it.** Press Esc twice, or use the stop control on the pill. The running task
   ends and anything queued behind it stays queued.

## What is already checked here, and what this run is the first to check

Checked on Linux, in CI, by a test that fails if it breaks:

- the engine loop against a scripted planner, the queue, the stop, and the
  plan-before-acting flow (`tests/test_engine_multi_task.py`, `tests/test_engine_plan_preview.py`);
- the pill's drawing, its sizes, its queue line, and every colour against AA contrast
  (`tests/test_pill.py`, `tests/test_pill_contrast.py`, `tests/test_pill_feed.py`);
- direct tools: documents and clips, code edits with diff/backup/undo, creating a file,
  and running the project's own tests afterwards (`tests/test_codetool.py`,
  `tests/test_engine_direct_tools.py`);
- the shipped audio-to-task chain against a real local transcription endpoint
  (`tests/test_voice_server_path.py`);
- the language label and the unsure state (`tests/test_intent.py`, `tests/test_live.py`).

Assumed until this run, because only a Windows machine can answer:

- the accessibility tree on real apps, and whether the element numbering matches what
  is on screen;
- screen capture through the capture ladder on your GPU, and at your DPI;
- the keyboard hook, the hotkey, and whether the pill window appears where it should;
- the client binary itself, and the protocol between it and the brain;
- what the real model decides, and how long it takes;
- the real microphone and the real recogniser, including anything about your Telugu.

## What this hand-run would prove, and what it would not

It would prove: the pieces exist and connect on your machine; a real model can drive
the loop on a real desktop; one concrete sentence produced one correct click; the pill
appears, updates and stops; and the numbers for how long a step takes.

It would not prove: that it behaves across other apps, monitors, DPIs or window states;
that the recogniser hears Telugu or Tenglish well - that needs several recorded
sentences and a comparison, not one run; that a long session stays correct; that it is
safe to leave running unattended; or anything about performance under load.

## Three settings a check needs on this machine

A hand-run on a desktop is the only thing that measures the parts the suite can only
shape. Three settings decided whether the last measurement lane could measure at all, and
they are written here so the next one does not spend an hour finding them:

- `DRISHTI_CONSENT=yes`, because a check has no panel in which to answer the screen-consent
  question. Without it a real provider is refused before the first frame, and the run looks
  like a silent brain rather than a refusal.
- `DRISHTI_LLAMACPP_BASE_URL` when the local server is not on port 8080.
- `model_first_token_s` raised for a local model on one vCPU: the default bound is shorter
  than a first token takes there, so the run times out before the model answers.
- `DRISHTI_FORCE_HOOK_REFUSED=1` makes the keyboard hook return Windows' refusal without
  calling `SetWindowsHookExW`, so the `RegisterHotKey` fallback can be run on a machine that
  does not refuse one. Evidence only, like `DRISHTI_PILL_CAPTURABLE`: nothing in the product
  sets it, and the fallback is what a machine with security software actually uses.
  `scripts/ci/hotkey_fallback_check.py` is the check, and the `windows-session` workflow runs
  it on every push to main.


## The pill check, on your own PC

Two checks in CI fail on a hosted runner by design: it cannot photograph the pill, and it
cannot press it. They are not required checks, and they pass on a real desktop. Run them on
yours, from the repository root, in PowerShell:

```
python scripts/ci/panel_toggle_check.py --exe "$env:LOCALAPPDATA\Programs\Drishti\drishti-client.exe" --out pill-check
```

It starts the client, finds the pill, photographs it, presses Ctrl + Alt + Space from
another application's focus, and prints `the chord opened the panel from another
application's focus` and `the chord closed it again`, or `FAIL:` with the reason. The
pictures are in `pill-check\`. Exit 0 is a pass, 1 is a product failure, and 2 is "could
not measure", with the reason printed.

```
python scripts/ci/icon_entry_check.py --exe "$env:LOCALAPPDATA\Programs\Drishti\drishti-client.exe" --out icon-entry --hold 30
```

Same shape for the icon: a fresh state folder, the client started with no arguments, the
pill photographed and pressed through its own window, and a failure if anything other than
Drishti's own window opened. Exit 2 is "could not measure", and the log says which part.
