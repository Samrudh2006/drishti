# State

Phase: 0 and the device-free half of phase 2.

## What passes
- `gradle testDebugUnitTest assembleDebug` green: 25 unit tests, 0 failures, debug APK built.
- Intent fast path: five recipes matched deterministically from English, Telugu, Hindi and Tenglish
  phrasings, with slots; unknown utterances return null so they reach the model.
- Verifier: a snapshot taken at or before dispatch can never verify; unreadable screen is UNKNOWN.
- Snapshot builder: password text redacted, invisible nodes dropped, node cap marks truncated.
- Voice routing: script decides te/hi/en, Tenglish by lexicon hit rate; one normaliser for four inputs.

## What is compiled but has never run
- Everything Android: the accessibility service, the snapshot reader against a real tree, the UI.
  No emulator and no device here, so no runtime claim is made.

## Next three
1. Integrate the voice-chain module (com/voice + sherpa-onnx kotlin-api + fetch scripts) per README-VOICE.md.
2. Executor: dispatch, settle on events, re-read, one fallback, abort semantics.
3. Phase 1 fixtures: real trees from Settings and YouTube Music on a device.

## Not measured
STT WER, latency p50/p95, task success, battery, memory, cold start, APK size per ABI. No number in
this repo is claimed without a run log under metrics/runs/.
