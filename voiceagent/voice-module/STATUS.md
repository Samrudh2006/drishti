# Voice chain: state of the work

Last updated: 21 Dec 2026, 08:22 IST.

## Where this stands

The chain is written, compiles, and its seam tests pass. Nothing has run on a
phone. The next two things, in order, are the optional Hindi download and the
ARM measurement.

## Done

- Model choice, measured on FLEURS dev with one scorer (`Cer.kt`, checked
  identical to the Python implementation that produced the numbers):

  | Language | Model | CER | RTF |
  |---|---|---|---|
  | Telugu | IndicConformer Telugu int8 (`nemo_ctc`) | 0.064 | 0.100 |
  | Hindi | IndicConformer Hindi int8 (`nemo_ctc`) | 0.054 | 0.102 |
  | English | Moonshine tiny int8 (`moonshine`) | 0.054 | 0.021 |
  | (rejected) | Dolphin base int8, Telugu | 0.258 | 0.036 |
  | (rejected) | Whisper tiny/base int8, Telugu | 1.212 / 1.358 | 0.12 / 0.26 |

- Dolphin is out of the build: it lost to IndicConformer on Telugu by four
  times and had no language prior for Hindi.
- Bundled payload is now Telugu 137.6 MB + English 124.0 MB + VAD 0.6 MB =
  262,178,076 bytes (250 MiB). Hindi is a 137.5 MB download.
- `ModelStore` is hybrid: bundled engines read from the APK through the asset
  manager, downloaded engines live in `filesDir/voice`. `ModelMissing(language,
  engineId, bytes)` is the typed result the consent screen needs.
- `ModelDownload` is resumable (HTTP Range into a `.part` file, continued from
  its length), verified (sha256 before the file is moved into place), and only
  runs when called.
- Fifteen tests pass: nine seam/config tests (per-language routing, a
  whisper-family model swapped in by config alone, four malformed configs
  rejected at load, `Cer` pinned to the six recorded self-test scores) and five
  download tests (verified fetch, resume, resume through a redirect, sha
  mismatch, 404, empty sha).

## Text to speech

`docs/tts-telugu.md` has the full landscape. Short version: no open Telugu voice
is both licensed for shipping and natural on a phone. MMS Telugu is the only one
runnable without a device (38.5 MB int8, CC-BY-NC-4.0, RTF 1.60 on this box) and
its licence blocks it. Supertonic 3 is MIT and on-device but has no Telugu. The
phone's own engine is the candidate, and the module now samples it:
`TtsEngine.synthesizeToFile` plus `VoiceBenchmark` writing
`filesDir/voice-samples/tts-<language>.wav`, with `requestToStartMs` and
`requestToDoneMs` recorded. The decision is one benchmark run on his phone.

## The Coqui Telugu ONNX export (the only path to a voice that is ours)

**Exported.** `tools/export-coqui-telugu.py` produces a working ONNX model -
114.2 MB fp32, 58.0 MB fp16 - that runs in onnxruntime and speaks Telugu. The
working route: rebuild the Coqui `Vits` model in Python from the scripted
module's `state_dict()` (0 missing, 0 unexpected keys), then export a branch-free
wrapper so the branches fold at trace time instead of becoming `onnx::If`. The
script reproduces it end to end.

int8 is a dead end for this model: the bytes are in the convolutional decoder,
onnxruntime CPU has no ConvInteger kernel, and quantising only MatMul/Gemm
leaves the file at 114.6 MB. fp16 halves it to 58.0 MB for the same audio.

**Still not shippable, and the second gate is now measured:** the model loads in
sherpa-onnx once its metadata is right (`sample_rate`, `n_speakers`, `language`,
`comment`, `add_blank=1`, `blank_id=83`), but sherpa-onnx 2.0.4 cannot tokenize
for it - no frontend for this model type, `phoneme_codepoints` unsupported, and
its token reader rejects multi-character symbols so Coqui's vocab cannot be
represented. Routes: ship `onnxruntime-android` with a small Kotlin tokenizer
(the model already takes `tokens` and returns `[batch,1,samples]`), or patch
sherpa-onnx upstream. Until then the shipped Telugu voice is the phone's own
engine, which is the right v1 answer anyway.

## Route 1 for the Coqui voice: built and verified on the JVM

`OnnxVitsTts.kt` (ONNX Runtime directly, next to sherpa-onnx) and
`CoquiTeluguTokenizer.kt` (Coqui's cleaning, longest-match, blank insertion).
Verified:

- tokenizer parity with Coqui on **120 real Telugu sentences: 0 mismatches**;
- a sentence with conjuncts and long vowels tokenises to the same 77 ids as
  Coqui, 0 characters dropped;
- `OnnxVitsTts` on the **fp16** model produces 2.87 s of Telugu in 1.88 s
  (RTF 0.66) with the Kotlin tokenizer, zero dropped characters;
- round trip through the Telugu recogniser scored CER 0.222 - the opening
  greeting was lost, which traces to the model's stochastic duration predictor
  (same ids, different audio length per session), not to the tokenizer.

Wired behind the seam: `SpeechSynthesizer` with `SystemSpeechSynthesizer`
(default) and `OnnxSpeechSynthesizer`, chosen by `tts.engine` in the config, and
`SpeechSynthesizerFactory` builds the right one. 18 tests pass.

Still to do on this route: add `onnxruntime-android` to Gradle, and run it on
ARM to get real timings. The vocabulary is Telugu
script only, so English words inside a sentence are dropped and reported.

## Decisions on record

- **v1 voice is the system engine.** The Coqui vocabulary is Telugu script only,
  so English words inside his sentences are dropped - and controlling YouTube and
  music by voice is his stated main use. The Coqui path stays built, selectable
  by one config value, as the alternative that is ours.
- **The stochastic duration predictor is not being chased.** It is real, it only
  matters if the Coqui voice ships, and it is his call by ear.
- **Do not report "exported" as "shippable".** Exported is a file that runs in
  Python; shippable is a file the phone loads and plays.

## Next, in order

1. **Run the benchmark on his phone** (or the emulator) and send back the three
   TTS wavs plus the ASR timings. That single run settles both the Telugu voice
   question and the ARM latency question.
2. **Optional Hindi download: path is tested, the app side is not.** Five tests in
   `DownloadTest` now cover a full verified download, resume from a `.part`
   file (the request carries a Range header and the bytes are not refetched),
   the same resume through a 302 redirect, a sha256 mismatch (file deleted,
   nothing left to load), a 404 (fails, does not hang), and an empty sha being
   refused. The redirect case is not hypothetical: Hugging Face answers with a
   302 to its CDN, and `HttpURLConnection`'s own redirect handling would have
   dropped the Range header and appended a whole file to a partial one, so
   redirects are now followed by hand with the header preserved. A sixth test checks a downloaded
   engine without a `download` block is rejected at config load. What is still
   unproven is the Android side: `ModelMissing` reaching the app, the consent
   screen, and a download interrupted by the OS killing the process. Those need
   a device or the emulator.
2. **GitHub Actions emulator job** as soon as the app repo exists. Run
   `VoiceBenchmark` on an ARM-capable emulator and report decode ms, RTF, RSS
   and TTS timings. The number that decides whether IndicConformer Telugu stays
   is speech-end to transcript for a three-second command; above ~2 s is a
   problem to fix with a shorter VAD window, not by going back to Dolphin.
3. **Memory on ARM.** Peak RSS here was 690 MB for IndicConformer Telugu against
   392 MB for Dolphin. If that gets the app killed by the OS on a real phone it
   outranks every accuracy number.
4. **Tenglish.** The worst Telugu clip (0.465) is English proper nouns inside
   Telugu. That is the open problem, and it belongs to the intent layer
   (normalisation) until there is a model that handles code-mixing.

## How to build and test here

```
export JAVA_HOME=/tmp/toolchain/jdk-17.0.21.1+2
JARS=/tmp/toolchain/json-20240303.jar:/tmp/toolchain/junit-4.13.2.jar:/tmp/toolchain/hamcrest-core-1.3.jar
/tmp/toolchain/kotlinc/bin/kotlinc -J-Xmx650m -jvm-target 17 \
  -classpath /tmp/toolchain/android-35/android.jar:$JARS -d /tmp/voice-out \
  src/main/java/com/voice/*.kt <sherpa-onnx kotlin-api sources> 
/tmp/toolchain/kotlinc/bin/kotlinc -J-Xmx650m -jvm-target 17 \
  -classpath /tmp/voice-out:$JARS -d /tmp/test-out src/test/java/com/voice/SeamTest.kt
java -Dfile.encoding=UTF-8 -cp /tmp/voice-out:/tmp/test-out:$JARS:kotlin-stdlib.jar \
  org.junit.runner.JUnitCore com.voice.SeamTest
```

The toolchain (JDK 17, kotlinc 2.1.0, android.jar API 35, junit, org.json) is in
`/tmp/toolchain`, and the model files and FLEURS clips used for measurement are
in `/tmp/asr`. Both are scratch: re-fetch with `tools/fetch_models.sh` and the
FLEURS dev split if they are gone.

## Open questions for the product owner

- Hindi as a download: confirm the consent copy needs the size and the
  language, nothing else.
- Whether a 250 MB APK is acceptable, or whether Telugu should also be a
  download so the APK stays small.
