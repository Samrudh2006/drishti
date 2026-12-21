# On-device voice chain

Speech to text, voice activity detection and text to speech, all on the phone,
all offline, no keys and no network. This is the voice half of the app; it does
not contain UI, an accessibility service or a planner.

## What runs

| Part | Model | Family | Bundled? | Bytes |
|---|---|---|---|---|
| Telugu | IndicConformer Telugu CTC, int8 | `nemo_ctc` | yes | 137,566,683 |
| English | Moonshine tiny, int8 | `moonshine` | yes | 123,967,539 |
| Voice activity | silero_vad | - | yes | 643,854 |
| Hindi | IndicConformer Hindi CTC, int8 | `nemo_ctc` | **no, downloaded** | 137,509,939 |

Bundled payload 262,178,076 bytes (250 MiB); Hindi adds 137.5 MB on top, and
only for someone who chooses Hindi. Text to speech uses the phone's engine and
costs nothing. Text to speech uses
`android.speech.tts`, which is free, offline and ships Telugu on most devices;
whether a given phone has a Telugu voice installed is asked at runtime
(`TtsEngine.availableLanguages`), never assumed.

Every language is on an IndicConformer CTC model except English, and each choice
came from a measurement on the same clips with the same scorer:

- **Telugu**: IndicConformer 0.064. Whisper tiny and base do not produce Telugu
  at all (1.212 and 1.358, romanised or Urdu-looking output), and Dolphin base,
  which shipped first, gets 0.258 - one character in four wrong, which is why it
  was replaced.
- **Hindi**: IndicConformer 0.054 against Dolphin's 0.322. Dolphin has no
  language prior in this runtime and drifts into Arabic script mid-word (see the
  diagnosis below).
- **English**: Moonshine tiny 0.054. Dolphin gets 0.870 on English because it is
  an Eastern-language model.

The cost of that accuracy is decode time: IndicConformer runs at RTF 0.10 where
Dolphin ran at 0.036, so a three-second command costs about 300 ms here instead
of 110 ms, and memory peak rose from 392 MB to 690 MB. Both are unmeasured on
ARM and both are on the list below.

## Files

```
src/main/java/com/voice/
  AsrEngine.kt        the seam: interface, LoadStats, AsrResult
  EngineFactory.kt    the only place a family name maps to an implementation
  SherpaOnnxAsr.kt    the one implementation, config-driven
  VoiceConfig.kt      config model and JSON parser
  ModelStore.kt       one-off copy of voiceagent/app/src/main/assets/voice -> filesDir/voice, measured
  VadGate.kt          silero VAD wrapper producing complete utterances
  AudioSource.kt      16 kHz mono capture in 20 ms frames
  TtsEngine.kt        system TTS wrapper with availability and timing
  VoicePipeline.kt    mic -> VAD -> recogniser -> callback, with stage timings
  VoiceBenchmark.kt   on-device measurement, emits one JSON object
  Cer.kt              the scoring instrument, identical to the one used to pick the model
voiceagent/app/src/main/assets/voice/
  voice_config.json   models, routing, VAD and TTS settings
  selftest.json       six real clips with reference transcripts, and TTS phrases
  selftest/*.wav      16 kHz mono, FLEURS dev, CC-BY-4.0
tools/fetch_models.sh downloads the model files, pinned by sha256
tools/fetch_jni.sh    downloads the prebuilt sherpa-onnx Android libraries
voiceagent/voice-module/docs/dolphin-finetune.md  the plan for replacing Dolphin's Telugu with his own fine-tune
src/test/java/com/voice/SeamTest.kt  tests for the seam and for the scoring instrument
```

## Two voices, one seam

`SpeechSynthesizer` is the interface; both implementations sit behind it and the
choice is one config value, `tts.engine`.

| Engine | What it is | Why |
|---|---|---|
| `system` (default) | the phone's own TextToSpeech | free, offline, streams while synthesising, and it can pronounce the English words he says inside Telugu |
| `onnx-coqui` | the CC-BY-4.0 Coqui Telugu voice, 58 MB fp16, through ONNX Runtime | ours, offline, and Telugu script only - it drops English words |

The default is the system engine for a measured reason, not a preference: the
Coqui vocabulary is 79 Telugu characters with no Latin letters and no digits, so
"YouTube" comes out as silence. Since controlling YouTube and music by voice is
the point of the app, that decides v1. The Coqui path stays built and selectable
because the system voice is not ours and can change under us.

Switching is `"tts": { "engine": "onnx-coqui" }` plus the two file paths, which
are already in `voice_config.json`. That path also needs
`com.microsoft.onnxruntime:onnxruntime-android` in Gradle, and the fp16 model in the coqui-te model directory under the app's assets. **That directory is not
in this repository and will not be:** model weights are excluded by design, because they are 58 MB of
non-source that belongs in a release asset with a published sha256. The voice is off by default and this build
speaks through the phone's own TTS engine. See `voiceagent/docs/MODELS.md`.

The system engine's own numbers - which languages it reports and its time to
first audio against total time - are measured by `VoiceBenchmark` on the device,
because they are facts about the phone, not about this code.

## Hindi is a download, on purpose

A third of a gigabyte in an APK is paid by everyone, including the person who
only ever speaks Telugu. So Telugu and English are bundled and Hindi is not:

- `voice_config.json` marks Hindi `"bundled": false` with a `download` block:
  base URL, total bytes, and a sha256 per file.
- `VoicePipeline.isReady("hi")` answers whether it is on the phone;
  `downloadBytes("hi")` gives the size to show before anything is fetched;
  `download("hi")` fetches it.
- Nothing is fetched unless the person chooses Hindi and agrees to the size.
- `prepare("hi")` throws `ModelMissing(language, engineId, bytes)` when it is not
  there, so the app can ask rather than fail. The pipeline reports
  `model_missing:hi` to its listener and keeps the other languages working.
- The download is resumable (HTTP Range into a `.part` file) and verified
  (sha256 before the file is moved into place), so a dropped connection or a
  substituted file cannot produce a model that loads.

The APK needs `INTERNET` permission for this; nothing else in the chain uses the
network.

## Where the models live

`voice_config.json` has `"modelSource": "assets" | "files"`.

- `assets` (default): sherpa-onnx reads the models out of the APK through the
  asset manager. The phone stores them once. Nothing is copied on first run.
- `files`: copy once into `filesDir/voice` and read from there. Costs a second
  copy of 228 MB on the phone, and buys model updates without a new APK.

The APK carries 228 MB of models either way, so the build should use
`abiFilters arm64-v8a` and keep `.onnx` uncompressed; that is the difference
between a 240 MB download and a 500 MB one.

## Integrating into the app

1. Copy `src/main/java/com/voice/` into the app's source set. The package is
   `com.voice`; rename it to the app's package if you prefer one namespace.
2. Add the sherpa-onnx Kotlin API sources (`OfflineRecognizer.kt`,
   `OfflineStream.kt`, `Vad.kt`, `FeatureConfig.kt`, `WaveReader.kt`,
   `QnnConfig.kt`, `HomophoneReplacerConfig.kt`, `KaldiModelConfig.kt`) from
   `sherpa-onnx/kotlin-api`. They are Apache-2.0.
3. `tools/fetch_jni.sh app/src/main/jniLibs 2.0.4` for the native libraries.
4. `tools/fetch_models.sh voiceagent/app/src/main/assets/voice` for the models.
5. Manifest: `<uses-permission android:name="android.permission.RECORD_AUDIO"/>`
   and, for Android 11 and later, the package-visibility query or the TTS
   engine will not be found:
   ```xml
   <queries>
     <intent><action android:name="android.intent.action.TTS_SERVICE"/></intent>
   </queries>
   ```
6. Gradle: keep the APK sane with
   `ndk { abiFilters += listOf("arm64-v8a") }` and
   `androidResources { noCompress += listOf("onnx") }`.
7. Every user-facing word lives in the app's strings, not here. Keys to add:
   `voice_listening`, `voice_transcribing`, `voice_error_microphone`,
   `voice_error_model_missing`, `voice_error_no_engine`,
   `voice_error_tts_language`. This module only ever reports a code
   (`mic_unavailable`, `vad_missing`, `engine_not_loaded`,
   `no_engine_for_language`).

Usage:

```kotlin
val config = VoiceConfigLoader.fromAssets(context)
val pipeline = VoicePipeline(context, config)
pipeline.install()              // first run only, copies the models once
pipeline.prepare("te")          // loads the model, stays warm
pipeline.start(object : VoicePipeline.Listener {
    override fun onSpeechStart() { /* show listening state */ }
    override fun onUtterance(u: VoicePipeline.Utterance) {
        // u.text, u.language, u.engineId, u.timings.speechEndToTranscriptMs
    }
    override fun onError(code: String) { /* map code to a string resource */ }
})
```

## The seam: what a replacement model has to provide

`AsrEngine` is the only thing calling code knows. Swapping the recogniser is a
config edit, not a code edit:

```json
{
  "id": "samrudh-whisper-small",
  "family": "whisper",
  "languages": ["te"],
  "numThreads": 2,
  "files": {
    "encoder": "samrudh/encoder.int8.onnx",
    "decoder": "samrudh/decoder.int8.onnx",
    "tokens": "samrudh/tokens.txt"
  }
}
```

and point `routing.te` at `samrudh-whisper-small`.

A model satisfies the seam when it has:

1. **Encoder and decoder ONNX files in sherpa-onnx's whisper layout**, int8 or
   fp32. That is the shape a fine-tuned whisper checkpoint exports to
   (`encoder.onnx`, `decoder.onnx`); the decoder is the big file because it
   carries the vocabulary.
2. **The matching `tokens.txt`** (whisper's 51,865-token vocabulary, one token
   and its id per line).
3. **The 80-mel, 16 kHz frontend**, which is what `FeatureConfig` passes and
   what whisper was trained on. A model with a different feature width needs a
   different `family`, not a config value.
4. **A language token it accepts** - for whisper-family models the pipeline
   passes the language into the recogniser config, so Telugu must be a language
   the checkpoint knows.
5. **A measured win, on the same instrument.** Add its clips to
   `voiceagent/app/src/main/assets/voice/selftest.json` and run `VoiceBenchmark`: the comparison is
   `Cer.kt` against the same FLEURS reference transcripts that produced
   Dolphin's 0.258. A model that arrives with its own benchmark number cannot
   be judged, and a number produced by a different normalisation is not a
   comparison.

A model that is not whisper-shaped (a CTC model, a transducer) needs a new
`family` branch in `EngineFactory` and `SherpaOnnxAsr`, which sherpa-onnx
already supports for several families. That is the only kind of change the seam
cannot absorb as configuration, and it is small: adding `nemo_ctc` for the Hindi
model was one branch in each file plus a config entry, about ten lines.

## Tests

`voiceagent/app/src/test/java/com/voice/SeamTest.kt` and `DownloadTest.kt`, fifteen tests, all
passing on the JVM:

- the shipped config validates;
- every language resolves to the configured engine, and an unrouted language resolves to nothing;
- **swapping in a whisper-family model is a config edit**: the same file with one extra engine entry and `routing.te` moved scores zero code changes and validates;
- a missing file role, a routing entry pointing at a missing engine, and an unknown family are all rejected at load with a message that names the problem;
- `Cer` reproduces the recorded self-test scores from `voiceagent/app/src/test/resources/cer-recorded.tsv`, so a change to the instrument cannot pass silently;
- a downloaded engine with no `download` block, and therefore no size to show, is rejected at load;
- a full verified download completes and leaves no `.part` file;
- a download resumes from the bytes already on disk and does not refetch them, including through a 302 redirect (Hugging Face always redirects to its CDN, and the redirect is followed by hand so the Range header survives);
- a sha256 mismatch deletes the file instead of leaving something loadable;
- a 404 fails instead of hanging, and an empty sha is refused.

Run them with the app's normal unit test task; nothing in them needs a device.

## Measured

All numbers below were produced by the scripts in this repo's history on
**x86-64, one CPU thread, sherpa-onnx 2.0.4**, using the same ONNX files the
phone loads. They are desktop numbers. Nothing here has been measured on a
phone yet; `VoiceBenchmark` is how that gets done.

Accuracy, FLEURS dev (CC-BY-4.0), `Cer.kt` normalisation:

| Language | Clips | Audio | Dolphin base int8 | Whisper tiny int8 | Whisper base int8 | Moonshine tiny int8 |
|---|---|---|---|---|---|---|
| Telugu (IndicConformer `nemo_ctc`) | 40 | 377 s | **0.064** | - | - | - |
| Telugu (Dolphin, replaced) | 40 | 377 s | 0.258 | 1.212 | 1.358 | - |
| Hindi | 12 | 137 s | 0.322 | 1.865 | - | - |
| Hindi (IndicConformer `nemo_ctc`) | 12 | 137 s | **0.054** | - | - | - |
| English | 12 | 95 s | 0.870 | 0.084 | - | **0.054** |

Speed and memory, same run:

| Model | Load | RTF | RSS after load | Peak RSS |
|---|---|---|---|---|
| Dolphin base int8 | 0.30 s | 0.036 | 219 MB | 392 MB |
| Whisper tiny int8 | 0.39 s | 0.120 | 244 MB | 414 MB |
| Whisper base int8 | 0.60 s | 0.260 | 328 MB | 569 MB |
| Moonshine tiny int8 | - | 0.021 | - | - |
| IndicConformer Hindi int8 | - | 0.102 | - | - |

Decode time against utterance length, one clip sliced (this is why a CTC model
is the right shape for short commands):

| Audio | Dolphin | Whisper tiny | Moonshine |
|---|---|---|---|
| 1 s | 44 ms | 161 ms | 13 ms |
| 2 s | 82 ms | 313 ms | 43 ms |
| 4 s | 153 ms | 409 ms | 105 ms |
| 8 s | 320 ms | 1158 ms | 266 ms |
| 11 s | 434 ms | 1267 ms | 123 ms |

Whisper pays a fixed cost because every clip is padded to a 30 s window; a
one-second command still pays about 160 ms before any audio is understood.

The six bundled self-test clips, per clip CER with the shipped routing:
0.226 (te), 0.250 (te), 0.250 (hi), 1.121 (hi), 0.222 (en), 0.091 (en).
The 1.121 is real and is kept: on that Hindi clip Dolphin emitted Urdu script.
Short clips score worse than the 40-clip Telugu average, which is worth knowing
before anyone quotes a single number for the product.

`Cer.kt` was checked against the Python implementation that produced the table
above: identical to four decimal places on all six clips, and that comparison is
now a test rather than a memory.

Voice activity detection, measured on a clip padded with 2.0 s of silence in
front and 1.5 s behind: one segment starting at 2.01 s (the speech onset) and no
segment for the silence. It costs 41.7 ms of CPU for 7.1 s of audio, RTF 0.0059,
and feeding it 20 ms frames or 32 ms frames gives identical segments.

## The Hindi script drift, diagnosed

On one of the six clips Dolphin produced Devanagari for the first half of the
sentence and Urdu script for the second, and on English it produces Arabic
script almost entirely. This is not a prompt token being set wrongly by this
code, and it is not a Hindi-specific failure:

- The decoded token stream contains **no language token at all** - no `<hi>`,
  no `<te>`, nothing in angle brackets - on any clip. The CTC branch is decoded
  with plain argmax, and the greedy decoder in sherpa-onnx pushes raw ids
  without filtering, so if a language token were emitted it would appear.
- Dolphin conditions its output on prompt tokens (`<lang><region><asr>`), and
  sherpa-onnx's Dolphin config exposes only the model path, with no way to pass
  them. So the recogniser runs with **no language prior**, and the shared
  multilingual vocabulary picks a script per token from the acoustics.
- That is consistent with what is observed: Hindi is mostly right and drifts on
  proper nouns, English collapses, Telugu is stable.

Consequences, stated plainly: Hindi is degraded in this build rather than
merely imperfect, English must not go through Dolphin (it does not - it goes
through Moonshine), and the fix is either a language-forcing path in sherpa-onnx
(not available today), a Hindi-specific model, or the fine-tune described in
`voiceagent/voice-module/docs/dolphin-finetune.md`.

## Not measured

Anything on ARM. Specifically: decode milliseconds and RTF on a phone, resident
memory on a phone, VAD behaviour on a real microphone in a real room, TTS
first-audio latency, model install time, and battery. Run `VoiceBenchmark` on a
device to replace this section with numbers.

## Licences

Dolphin base: Apache-2.0 (DataoceanAI, weights and code). Moonshine tiny:
MIT (Useful Sensors). silero_vad: MIT (Silero). sherpa-onnx: Apache-2.0.
FLEURS clips: CC-BY-4.0 (Google), attributed in `NOTICE-voice.md`.
