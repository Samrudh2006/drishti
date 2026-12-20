# Real-Laptop Evidence

Date: 2026-12-20

This page records only measurements actually produced on a real Windows laptop using
`tools/firstrun/run_firstrun.ps1`, `tools/probe_uia.py`, and `tools/perf/measure_task.py`.
Cells marked **Not measured** were not run on this laptop and are not estimated.

## Machine

| Property | Measured value |
| --- | --- |
| OS | Windows 11 Pro 26H2 (registry `ProductName`: `Windows 10 Pro`, build `26300.10251`) |
| Display | `1920x1080` physical, `120` DPI (`125%` scaling; `doctor` reports `@1.25x` after P2-4) |
| RAM | `7.81 GB` |
| GPU | `Intel(R) UHD Graphics` (`1 GB` reported, no dedicated VRAM; CPU-only Ollama) |
| Python | `3.13.15` |
| Ollama | `0.40.25` |

## App & Scaling Matrix

| App | `1920x1080 @ 125%` | `1920x1080 @ 150%` |
| --- | --- | --- |
| Notepad (Store `11.2609.11.0`) | `tools/probe_uia.py`: `36` elements; `run_firstrun.ps1` Check 4 on `0.1.9`: **FAIL** (`exit=2`, no JSON) | Not measured |
| File Explorer (`CabinetWClass`) | `tools/probe_uia.py`: `22` elements; `run_firstrun.ps1` Check 6 on `0.1.9`: **FAIL** (`exit=2`, no JSON) | Not measured |
| Chrome | Not measured | Not measured |
| Excel | Not measured | Not measured |
| VS Code | Not measured | Not measured |

## First-Run Harness Baseline (`Drishti 0.1.9`, `20261220-115022`)

| Check | Result | Detail |
| --- | --- | --- |
| 1 installer found | PASS | `Drishti-0.1.9-setup.exe` (`93,707,517` bytes, SHA256 `521A73F9A541F4950AC845B7E86F17AC4C0AAF38818D4F9500BB93E10719F199`) |
| 2 installed version matches | FAIL | `cli='Drishti 0.1.9'`, `file=''`, `product=''` (PE VersionInfo empty) |
| 3 element helper runs | PASS | `exit=2` (`445 ms` recorded) |
| 4 element helper returns a tree | FAIL | no JSON reply on stdout (`exit=2`, `495 ms`) |
| 5 element helper second call (warm) | FAIL | no JSON reply on stdout (`exit=2`, `573 ms`) |
| 6 element helper File Explorer | FAIL | no JSON reply on stdout (`exit=2`, `629 ms`) |
| 7 `brain.log` exists | FAIL | not found under `%APPDATA%\drishti`, `%LOCALAPPDATA%\drishti`, or `%USERPROFILE%\.drishti` |
| 8 real task end to end | FAIL | not run: Check 4 failed |
| 9 what install left behind | PASS | footprint recorded |
| 10 uninstall is clean | FAIL | `exit=0`; left `Programs\Drishti` (`4` items), `Local\drishti` (`3` items), `Roaming\drishti` (empty) |

`THE PRODUCT READS A WINDOW: NO` (on `0.1.9`)
`COLD ms / WARM ms: 495 / 573`

## Local Model Performance (`tools/perf/measure_task.py`, 3 runs each)

| Model / prompt config | Exact prompt tokens | Cold `prompt_eval` (Run 1) | Median first token | Median model total | Output returned |
| --- | ---: | ---: | ---: | ---: | --- |
| `qwen3-vl:2b`, full prompt | `2621` | `77,282 ms` | `15,695.4 ms` | `15,695.4 ms` | `''` (all 64 tokens in `message.thinking`) |
| `qwen3-vl:2b`, compact + `think: false` | `234` | `771 ms` | `7,899.1 ms` | `7,899.1 ms` | `''` (Ollama `0.40.25` still emitted `<think>`) |
| `qwen2.5:1.5b`, full prompt | `2619` | `88,357 ms` | `459.4 ms` | `1,515.3 ms` | `'type "Hello, world!"'` |
| `qwen2.5:1.5b`, compact prompt + compact elements (harness-built) | `319` | `7,020 ms` | `173.1 ms` | `2,639.4 ms` | `'click 509 470\ntype "hello"\npress KEY "Enter"'` |
| `qwen2.5:1.5b`, concrete `press enter` + no-pipe rule | `240` | `5,971 ms` | — | `5,971 ms` (1 non-streaming call) | `'click 509 470\ntype "hello"\npress enter\nclick 830 169'` |

The compact rows were measured with `tools/perf/measure_task.py` as it was on 20 December, which built its own compact prompt and element lines: the counts are exact Ollama token counts of those strings, not of `compact_system_prompt()` and `Snapshot.render_compact()`. The harness now renders both columns with the shipped functions, so a re-run on this laptop is what puts exact counts on the code the product sends.

## What Is Not Measured Here

- `1920x1080 @ 150%` scaling.
- Chrome, Excel, and VS Code element walks and task runs.
- Live end-to-end rebuilt `Drishti 0.2.0` installer (PyInstaller and Inno Setup `ISCC.exe` are not installed on this laptop).
- Live offline Telugu/Hindi/English/Tenglish speech transcription (system Python lacks `onnx-asr`, `onnxruntime`, `indic_transliteration`, and downloaded model weights).
- Windows code signing (no SignPath credentials or OV/EV certificate on this laptop).
