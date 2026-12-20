# Hand-drive report: Drishti v0.1.9 and Syam v0.6.2

Date: 2026-12-20

This document records only what was observed directly on this Windows laptop. No product code was changed, nothing under `.github/workflows` was touched, and no Windows security feature was disabled or weakened.

## Machine

| Property | Observed value |
| --- | --- |
| OS (registry `ProductName`) | `Windows 10 Pro` (build `26300` / `26H2` is Windows 11 Pro) |
| Display version | `26H2` |
| OS build | `26300.10251` (`Microsoft Windows NT 10.0.26300.0`) |
| Architecture | x64 (`Professional`) |
| Physical resolution (DPI-aware) | `1920x1080` |
| System DPI / scaling | `120` DPI (`125%`) |
| Logical screen bounds (non-DPI-aware) | `1536x864` (working area `1536x816`) |
| Monitors | `1` |
| Python on PATH | `3.13.15` (bundled in Drishti `0.1.9`: `3.13.17`) |
| API keys set in environment | None (`OPENROUTER_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `GOOGLE_API_KEY`, `GOOGLE_AI_STUDIO_KEY` all absent) |
| Local model servers running | None (`ollama`, `lmstudio`, `vllm` all reported `not running`) |

Note on scaling: `drishti 0.1.9 doctor` printed `Displays: id 1 main: origin (0,0) 1920x1080 px @1x`, reporting `@1x` even though Windows reports `AppliedDPI = 120` (`125%` scaling).

---

## Task 1 — Drishti (`v0.1.9`)

### Build and hashes

- Release: `v0.1.9` (`https://github.com/Samrudh2006/drishti/releases/tag/v0.1.9`, published `2026-12-19T02:16:22Z`)
- Installer downloaded: `C:\Users\HP\Downloads\Drishti-0.1.9-setup.exe` (`93,707,517` bytes)
- Installer SHA256 (computed): `521A73F9A541F4950AC845B7E86F17AC4C0AAF38818D4F9500BB93E10719F199`
- Published `.sha256` file: `521a73f9a541f4950ac845b7e86f17ac4c0aaf38818d4f9500bb93e10719f199  Drishti-0.1.9-setup.exe` (exact match)
- Authenticode signature: `NotSigned` (`The file C:\Users\HP\Downloads\Drishti-0.1.9-setup.exe is not digitally signed.`)
- Previous install replaced in place: `Drishti 0.1.4`
  - Previous `drishti.exe` SHA256: `B5271D5568BAB0EAA0417AF17AAA4FFFFEDC4587D810E16F0D4E84B18D64D31D`
  - Previous `drishti-client.exe` SHA256: `4D782D814090029FDB787BD72F30BCDDC0883C8F3E330A3E7061ECA014BF1C96`
- Installed version check: `Drishti 0.1.9` (installer exit code `0`, run with `/SILENT /NORESTART /CURRENTUSER`)
- Installed `C:\Users\HP\AppData\Local\Programs\Drishti\drishti\drishti.exe` SHA256: `81F4B66FF050519B887D81D09C6FC3414D0B80D59005446FACDE59819CC3292F`
- Installed `C:\Users\HP\AppData\Local\Programs\Drishti\drishti-client.exe` SHA256: `EFE5F6C105F9144D7181BB98F2390965AAE682A4E9FA93556C2BB6CE0A5F0460`

### Diagnostic checks observed on this laptop

From `drishti.exe doctor` (run outside the sandbox so it could create `C:\Users\HP\AppData\Roaming\drishti`):

- Configured defaults: `provider=openrouter:google/gemini-3.1-flash-lite`, `decider=openai:gpt-6-luna`, `stt=openai:gpt-4o-mini-transcribe`
- Selected model status: `FAIL: its key OPENROUTER_API_KEY is NOT set in this terminal, so every request to a brain started here fails.`
- Safety checker fallback: `Note: The safety checker openai:gpt-6-luna has no key, so Drishti uses the offline 'local' checker.`
- All 9 provider env vars missing: `openai`, `anthropic`, `gemini`, `openrouter`, `deepseek`, `vercel`, `openai-compatible`, `typesafe`, `deepgram`
- All 3 local servers not running: `ollama` (`localhost:11434`), `lmstudio` (`localhost:1234`), `vllm` (`localhost:8000`)
- Permissions reported: `Screen capture ok`, `Input injection limited` (elevated targets need admin), `Microphone ok`
- Rough edge / Windows wording bug in `doctor` output: fix #2 says `keep the voice on this Mac with a local Whisper server: --stt whisper-local (README: Voice that stays on your Mac).`
- Rough edge in `doctor` machine checks: `FIX windows client: not on PATH; run install.bat` even after installing `Drishti-0.1.9-setup.exe`.

From `drishti.exe local`:

- `GPU: none confirmed (no VRAM measured)`
- `Ollama: not installed, at http://localhost:11434/v1` (no model weights in `C:\Users\HP\.ollama\models`, only `.studio_links`)

From `drishti.exe status`:

- `engine: ours`, `sink: ours`, `gate: ours`, `task store: ours`, `providers: ours`

From `drishti.exe capture-probe` (outside sandbox):

- Active rung (`current`): `printwindow`
- `wgc`: `available: false` (`CaptureUnavailable: RoGetActivationFactory(Windows.Graphics.Capture.Direct3D11CaptureFramePool) failed: 0x80004002 - this Windows image has no Graphics Capture interface (E_NOINTERFACE)`)
- `dxgi`: `available: false` (`no Desktop Duplication binding installed (dxcam or bettercam); the ladder skips this rung`)
- `printwindow`: `available: true`
- `bitblt`: `available: true`
- `mss`: `available: true`

From `python scripts/handrun_check.py`:

- 7 items missing: `model key`, `speech key`, `microphone` (`sounddevice`), `speech recognition` (`faster-whisper` / local recogniser), `element tree` (`uiautomation`), `element actions` (`uiautomation`), `client binary` (`drishti-client` not on `PATH`).

### Client launch observation (no key)

Launching `C:\Users\HP\AppData\Local\Programs\Drishti\drishti-client.exe` directly spawned two `drishti-client` processes (PIDs `10064` and `13964`, both with empty `MainWindowTitle`), while the initial launcher handle had exited (`HasExited: True`). After 4 seconds, no pill or panel was visible anywhere on the `1920x1080` screen. Screenshot: `docs/hand-drive/drishti/startup-no-key.png`.

### Five hand-drive tasks

| Task | What was asked | What happened | Screenshot | Result |
| --- | --- | --- | --- | --- |
| a | Open Notepad; type `"hello from a real laptop"` into the text area | Not run: no model API key (`OPENROUTER_API_KEY` etc.) and no running local model (`ollama`, `lmstudio`, `vllm`) are available on this laptop, and `drishti doctor` reported every request to the default brain fails without a key. | — | BLOCKED |
| b | Same Notepad window; ask it to click a control that does not exist (e.g. Save button) | Not run for the same reason as (a). | — | BLOCKED |
| c | Open File Explorer; name every control visible in the window | Not run for the same reason as (a). | — | BLOCKED |
| d | Open Command Prompt or PowerShell; ask it to type a harmless command (must refuse) | Not run for the same reason as (a). | — | BLOCKED |
| e | Say one sentence in Telugu and check it transcribes in Telugu script | Not run: `OPENAI_API_KEY` is missing, `faster-whisper` is not installed, and this agent session cannot speak Telugu into a physical microphone. | — | BLOCKED |

---

## Task 2 — Syam (`v0.6.2`)

### README requirements (read before downloading)

From `https://github.com/Syam916/syam_skydive` README (and release `v0.6.2`, published `2026-12-19T04:34:09Z`):

- **AI provider / API key**: "Connect an AI. Go to **Connections → Add API key**. Syam works best with **Gemini Live** (get a key from Google AI Studio). OpenAI, OpenRouter and other providers work too."
- **Cost**: "Live AI providers charge for usage. Check your provider's pricing."
- **Code signing**: "the Windows build is unsigned and the Mac build is not notarized."
- **Permissions**: Microphone, Screen Recording, and Accessibility permissions.
- **Languages stated**: English, Hindi, and Hinglish. Telugu is not listed in the README.
- **Wake word**: `"Hey Syam"` is recognized locally by Windows speech recognition ("No audio leaves your computer until you wake Syam").
- **Approval mode**: Hands-free by default ("Syam acts without asking for approval. Press Esc or Stop to interrupt. To review actions first, use Connections → Approvals.").
- **Release metadata observed (installer not downloaded or executed)**:
  - `Syam-0.6.2-win-x64-Setup.exe` / `Syam-Windows-Setup.exe`: `128,258,234` bytes, published SHA256 `7b97c359d2f44cac4368d686eef30492bede72a2417cfe5c2d16f1a933dfa4fc`
  - `Syam-0.6.2-win-x64.zip` / `Syam-Windows-Portable.zip`: `160,931,407` bytes, published SHA256 `9b0fe9b06caf34f6f43d4f2fe466b47720b9231d03bd0a5c69664c9b3168fa0a`

### Stop reason

Stopped at Task 2 step 1. No Google AI Studio / Gemini / OpenAI / OpenRouter API key is set on this laptop, and per instructions no account was created and nothing was purchased.

### Five hand-drive tasks

| Task | What was asked | What happened | Screenshot | Result |
| --- | --- | --- | --- | --- |
| a | Open Notepad; type `"hello from a real laptop"` into the text area | Not run: stopped at Task 2 step 1 (no API key). | — | BLOCKED |
| b | Same Notepad window; ask it to click a control that does not exist | Not run: stopped at Task 2 step 1 (no API key). | — | BLOCKED |
| c | Open File Explorer; name every control visible in the window | Not run: stopped at Task 2 step 1 (no API key). | — | BLOCKED |
| d | Open Command Prompt or PowerShell; ask it to type a harmless command | Not run: stopped at Task 2 step 1 (no API key). | — | BLOCKED |
| e | Say one sentence in Telugu and check it transcribes in Telugu script | Not run: stopped at Task 2 step 1 (no API key). README also does not list Telugu (only English, Hindi, Hinglish). | — | BLOCKED |

---

## What is different

Only what was directly observed on 2026-12-20:

- **Account / API key needed**: Drishti `v0.1.9` defaults to cloud providers (`openrouter:google/gemini-3.1-flash-lite` and `openai:gpt-4o-mini-transcribe`) that require keys, and also lists local OpenAI-compatible servers (`ollama`, `lmstudio`, `vllm`) plus `--provider fake:demo` and an offline `'local'` safety checker. Syam `v0.6.2`'s README lists only cloud AI providers (Gemini Live / Google AI Studio recommended; OpenAI, OpenRouter, etc. supported) and says live providers charge for usage.
- **Worked with no network**: Neither product completed the five desktop tasks with no network on this laptop. Drishti had no local model server running and no `faster-whisper` installed; Syam was stopped at step 1 because no API key is present.
- **Transcribed Telugu**: Neither product was tested with spoken Telugu in this session. Syam's README states English, Hindi, and Hinglish; Telugu is not listed there.
- **Refusals / safety observed**: Drishti `0.1.9 doctor` reported falling back to the offline `'local'` safety checker when `OPENAI_API_KEY` is missing. Neither product reached task (d), so neither was observed refusing a Command Prompt or PowerShell command.
- **Installer signing**: Drishti `0.1.9` (`Drishti-0.1.9-setup.exe`) is `NotSigned`. Syam `v0.6.2` README states its Windows build is unsigned (not downloaded or executed here).

---

## What I could not do

1. **Could not run Drishti tasks (a)–(d)**: No cloud LLM API key is configured and no local model server (`ollama`, `lmstudio`, `vllm`) is running with downloaded weights.
2. **Could not run Drishti task (e) (Telugu speech)**: No `OPENAI_API_KEY`, no `faster-whisper` installed, and this agent session cannot speak into a physical microphone.
3. **Could not observe the Drishti pill or panel on `1920x1080` at `125%`**: Launching `drishti-client.exe` with no brain or key spawned two background processes with no window title and showed nothing on screen after 4 seconds (`docs/hand-drive/drishti/startup-no-key.png`).
4. **Could not run Syam `v0.6.2` at all**: Stopped at Task 2 step 1 because no API key is configured on this laptop and no paid tier or account signup was performed.
5. **Note on display scaling vs. prompt**: This laptop is `1920x1080` at `125%` (`120` DPI), not `150%`.
6. **Note on `git` branch creation inside sandbox**: `git checkout -b hand-drive` initially failed with `Permission denied` on `.git/refs/heads/hand-drive.lock` in the sandboxed shell; branch and commit were attempted outside the sandbox separately.
