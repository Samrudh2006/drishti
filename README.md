# Drishti

A local screen-and-voice agent for Windows: you talk or type, it sees the screen
and clicks, types and navigates for you, and it builds files directly when the
result is a file rather than an app state.

- Engine: freefall, vendored at `027b9aa6bb` (MIT, `LICENSE-freefall`, `NOTICE`).
- Our layer: `src/drishti` - task splitter and queue, file builder, speech
  backends, changed-rect algorithm, free-model list, indicator, harness, the
  skills format and matcher, the recording and replay model, CLI.
- Install and run: `WINDOWS.md`.
- Own-client plan: `docs/OWN-WINDOWS-CLIENT.md`.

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

No GPL or AGPL code, tables or constants are used anywhere in this tree.

## What is proven, and where

| Piece | How it was checked | Where |
|---|---|---|
| Task queue: one utterance becomes several tasks, run in order | `tests/test_scheduler.py` against the engine's real TaskStore | Linux, passing |
| Live session: both tasks run over the protocol | `tests/test_harness_protocol.py` - real brain, real WebSocket, no stubs except the model | Linux, passing |
| File builder: pptx, docx, png, gif, mp4 | `tests/test_deliver.py`, files opened back and inspected | Linux, passing |
| Speech backends, free-model list, indicator, changed rect | unit tests | Linux, passing |
| Skills: load a skill folder, match a request to it, run its fixed steps | `tests/test_skills.py` | Linux, passing |
| Recording and replay: a recording replays as fixed selector steps | `tests/test_record.py` | Linux, passing |
| The recorder, the selectors, and replay against a live window | - | **never run** |
| Input structs and the pixel-to-absolute mapping | `tests/test_geometry.py`, `tests/test_windows_client.py` (platform-free part) | Linux, passing |
| DPI awareness, virtual desktop, SendInput on a real desktop | `tests/test_windows_client.py`, marked `windows` | **never run** - the CI windows job runs it |
| The Windows client end to end: MSI install, handshake, capture, clicks | - | **never run anywhere** |
| PyInstaller build and installer signing | `packaging/drishti.spec`, `packaging/SIGNING.md` | **never run** |
| Model latency and per-step timings | - | needs his machine: `python -m freefall bench capture` |

Anything in the last five rows is labelled unexecuted wherever it is mentioned.
`run.bat` starts in `--mode dry-run` for that reason, and `drishti doctor`
reports each piece separately instead of a single pass.

## Checks

```
pytest -q                                   # 104 passed, 4 skipped (windows-marked)
ruff check src/drishti tests                # clean
mypy --strict src/drishti                   # clean, 17 files
pytest --cov=drishti --cov-fail-under=80    # 80.58% at the time of writing
```

CI runs all four on ubuntu (3.11 and 3.12) and the suite on windows-latest,
where the `windows`-marked tests execute. The coverage floor only goes up.
