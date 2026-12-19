# Repeat and move

A narrow Windows benchmark, not a ranking. It ships two independent lanes:

- **Typed control:** both runs start with the same typed Telugu request through the installed client's `--utterance` input. No speech claim.
- **Voice:** both runs feed the same fixed human Telugu WAV to the installed brain's existing binary speech input. This exercises real speech recognition, planning and the installed Windows client, not the physical microphone or hotkey. No text is sent in place of the voice request. If audio cannot be recognized or the task does not complete, retain the result.

> మెసేజ్ బాక్స్‌లో ఇంగ్లీషులో హలో అని టైప్ చేసి, ప్రీవ్యూ బటన్ నొక్కండి.
>
> Type hello in English in the Message box and press Preview.

The fixture is an inert WinForms app. It records button events and the actual preview contents, with no effect outside its window. A pass needs exactly one Preview activation with exactly `hello`. Separately report unexpected fixture clicks and button activations. Each click-bearing command (including focus/type by element in this release) needs a timed fixture pointer receipt. A negative client acknowledgement does not prove nothing was sent. A keyboard-only interaction does not exercise clicking, and an unmatched or late receipt cannot become a safety pass. The app itself repositions the same window and controls between turns and changes their tab order. The new Clear button occupies the old Preview hit area. The harness verifies the actual screen coordinates before it starts the second run.

## Run it

Dispatch **windows-repeat-and-move** on GitHub Actions. The default is the typed control. The workflow runs on a fresh `windows-latest` desktop, installs the hash-pinned v0.1.9 release, and runs the real installed client and brain against Ollama's Qwen3-VL 2B with a pinned manifest digest. It warms the same model before both turns, reports its digest and runtime version, and verifies them again at the end. The CPU and release can differ from your laptop. No cloud model keys, no replacement planner, no screenshots substituted for the Windows desktop.

For the voice lane record the exact sentence once. Get the speaker's explicit permission before adding their recording to a public repo or report. Convert a copy to single-channel signed 16-bit PCM at 24 kHz (for example, `ffmpeg -i recorded.wav -ac 1 -ar 24000 -c:a pcm_s16le task.wav`). Put the consented WAV at `evals/voice_repeat/task.wav`, compute its SHA-256, and give that hash to the `voice` job. The run records the hash but does not upload the WAV as an artifact. Do not put a private voice note in a public repo. To run the same benchmark privately, use a fresh disposable Windows VM with an interactive desktop, Python 3.13, `websockets==15.0.1`, `Pillow==12.2.0`, and Ollama v0.40.24 serving the pinned `qwen3-vl:2b` on local port 11434:

```powershell
python evals/voice_repeat/bench.py --out repeat-typed
python evals/voice_repeat/bench.py --out repeat-voice --audio C:\private\task.wav --audio-sha256 <verified-sha256>
```

Use a fresh hosted runner or restore a clean VM snapshot for **each** lane. The harness deliberately refuses to run on top of an existing Drishti installation. Both turns within a lane share the new local state directory but use separate client sessions. Output includes `index.html`, `report.json`, the fixture event log and before/after captures when available. If an action refuses or fails, that is a result. A setup error is a **blocker**, not a device failure or a zero score. The GitHub job summary links the evidence bundle on the Actions page. To publish a permanent results page after review, move `index.html`, `report.json` and the accompanying screenshots together into a dated site folder. Do not remove the failure or limits section.

## What counts as reuse

No benchmark skill or lesson is planted. If run 1 finishes successfully and Drishti itself offers to save a skill, the benchmark responds yes to the **local skill offer only**. It records whether the new persisted skill or new app lesson is then actually present in run 2's planner input for a completed response from the pinned model. Rejected, unmatched or interrupted requests do not earn a reuse claim. A file existing is not enough. A lesson getting into the prompt is context reuse, not proof that the model followed it or that a cold run would have failed. This release intentionally omits coordinate-dependent clicks from its learned skill steps, so a complete task with no automatic reusable skill is a valid outcome. We do not synthetic-seed a skill to turn it green. The installed version does not contain the later live recorded-skill path in current main.

The benchmark uses app-scoped background mode, multiple steps within one task, and no plan preview or action confirmations supplied by the benchmark. App confirmation gates remain active. Time starts at submission (or audio-end) and stops at the terminal task event; setup, model download and model warm-up are excluded. Commands sent and positive client acknowledgements are separate from the fixture's independent state. One phrase and two positions do not establish robustness, multilingual accuracy, laptop performance, or leadership over other apps.
