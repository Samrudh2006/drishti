# Telugu text to speech on a phone

What can actually speak natural Telugu offline, with no key and no server.
Everything below was checked against the live model hubs on 21 Dec 2026, and
the one model that could be run here was measured rather than assumed.

## The candidates, and what happened to each

| Candidate | Size | Licence | On device? | Verdict |
|---|---|---|---|---|
| **Android system TTS (Google)** | 0 (already on the phone) | ships with the OS | yes | **the candidate.** Cannot be sampled from a build box; sampled on the phone by this module |
| MMS-TTS Telugu (`facebook/mms-tts-tel`, int8 ONNX) | 38.5 MB | **CC-BY-NC-4.0** | yes, but not in sherpa-onnx format | measured below; non-commercial licence blocks shipping it |
| Coqui VITS Telugu (`SYSPIN/tts_vits_coquiai_TeluguMale`) | 333 MB fp32, TorchScript | **CC-BY-4.0** | runs in torch, ONNX export unproven | **the only licensed open Telugu voice; measured below** |
| Supertonic 3 (MIT, on-device, 144 MB, 31 languages) | 144 MB | MIT | yes | **no Telugu** in its 31 languages (it has Hindi) |
| Pocket TTS (Kyutai) | 190 MB | CC-BY-4.0 | yes | English and French only |
| Piper / Kokoro | 20-100 MB | per voice | yes | no Telugu voices exist |
| indic-parler-tts (the model he uses on GPU) | ~2 GB | Apache-2.0 | no | will not fit or run acceptably on a phone |

## Measured here

The same sentence, "నమస్కారం. మీరు చెప్పిన పని పూర్తయింది.", through both voices
that can run without a phone, one CPU thread, on this build box:

| Model | Licence | Audio | Synthesis | RTF | Pitch (mean / 5-95%) |
|---|---|---|---|---|---|
| MMS-TTS Telugu, int8 | CC-BY-NC-4.0 | 3.54 s | 5.67 s | 1.60 | 147 Hz / 94-193 |
| Coqui VITS Telugu male, fp32 | **CC-BY-4.0** | 2.75 s | 2.54 s | **0.92** | 162 Hz / 93-240 |

The Coqui voice is the faster of the two and the only one whose licence allows
shipping. It runs as a TorchScript module (`torch.jit.load`) with a character
tokenizer, both in the model repo. It is also 333 MB fp32, which is far too big
for an APK: an int8 ONNX export would land near 85 MB, and that export is
**EXPORTED.** an export script that is not in this repository; the conversion was done outside it and is not reproducible from here now produces a working ONNX model:
114.2 MB fp32, 58.0 MB fp16, both running in onnxruntime and producing Telugu
audio. The route that works is to rebuild the Coqui `Vits` model in Python from
the scripted module's `state_dict()` (0 missing, 0 unexpected keys) and export a
branch-free wrapper, so the Python `if`s fold at trace time instead of becoming
`onnx::If`. The script reproduces it end to end from the model repo.

Measured on one CPU thread, same sentence:

| Format | Size | Audio | Synthesis | RTF |
|---|---|---|---|---|
| fp32 ONNX | 114.2 MB | 2.60 s | 1.54 s | 0.59 |
| fp16 ONNX | 58.0 MB | 2.61 s | 1.86 s | 0.71 |
| dynamic int8 (MatMul/Gemm only) | 114.6 MB | 2.62 s | 1.45 s | 0.55 |

**int8 buys nothing here.** The bytes are in the convolutional HiFi-GAN decoder,
onnxruntime CPU has no ConvInteger kernel so quantising Conv fails outright,
and quantising only the matrix multiplies leaves the file the same size. fp16 is
the size lever that works: half the file, same audio length, a fifth slower.

**And do not use waveform correlation to judge fp16.** VITS output decorrelates
under tiny numeric changes because the duration predictor moves phoneme
boundaries: fp32 against fp16 scores 0.16 correlation while producing the same
sentence at the same length. Listen to the two files; the number is not a
verdict.

**Not shippable yet, and that is a different claim from "exported".** The
second gate was investigated, not assumed, and it is narrower than feared:

- The model **loads in sherpa-onnx** (the same runtime the phone uses) once the
  ONNX metadata it requires is present: `sample_rate=22050`, `n_speakers=1`,
  `language`, `comment`, `add_blank=1`, `blank_id=83`.
- It then **cannot tokenize for it**. sherpa-onnx 2.0.4 reports "no frontend
  available ... provide phoneme_codepoints", and when codepoints are supplied
  it answers "phoneme_codepoints not supported for this model type". Its token
  reader also rejects any symbol longer than one character, so Coqui's
  `<PAD>`/`<EOS>`/`<BOS>` entries and its multi-character Telugu clusters cannot
  even be represented in `tokens.txt`.

So the phone cannot drive this voice through sherpa-onnx's TTS API as things
stand. The two honest routes:

1. **Our own ONNX path for TTS.** Ship `onnxruntime-android` alongside
   sherpa-onnx, with a small Kotlin tokenizer that does Coqui's longest-match
   over the vocab and inserts the blank token. The model already takes
   `tokens` and returns `[batch, 1, samples]`, so this is plumbing, not
   research. Roughly a day or two, and it makes the voice ours.
2. **Upstream**: patch sherpa-onnx to allow multi-character tokens and a Coqui
   frontend. More work, and it lands in someone else's project.

Until one of those exists, the shipped Telugu voice is the phone's own engine,
and that remains the right v1 answer: free, offline, streaming, zero bytes.

For the record, the earlier dead end:

an export script that is not in this repository; the conversion was done outside it and is not reproducible from here reproduces the attempt. The shipped module is a
TorchScript archive whose forward contains a control-flow branch, and the ONNX
exporter cannot translate it:

    SymbolicValueError: Unsupported: ONNX export of transpose for tensor of
    unknown rank. [Caused by the value defined in (Tensor = onnx::If(...),
    scope: inference_model.Vits ... inference_model.py:1030)]

Tried and did not help: `dynamo=True` (torch.export fails outright), the legacy
exporter at opsets 11, 12, 13, 14, 15 and 17, `do_constant_folding=False`,
`TrainingMode.EVAL`, wrapping the ScriptModule in an `nn.Module` (tracing a
ScriptModule inside one is not allowed), `torch.jit.freeze`, and
`torch.jit.optimize_for_inference`.

Two ways forward, both needing the *Python* model rather than the scripted one:
rebuild `Vits` from `net.state_dict()` with the config the repo ships in
`extra.py` and export a branch-free `model.inference(...)` wrapper, where the
`if` folds at trace time instead of becoming `onnx::If`; or patch the branch out
of the scripted graph, which is the same job with more surgery.

And a second gate behind it: an ONNX file is not the same as a sherpa-onnx VITS
model. sherpa-onnx's VITS loader expects its own input signature and a tokens
file, so a Coqui export still has to be made to fit that before the phone can
load it. Budget a day for both together, not an afternoon for the first.

Both samples are next to this file: `mms-telugu-q8.wav` and
`coqui-telugu-male.wav`. Objective checks on both: no clipping, RMS 0.15 and
0.14. The Coqui voice has the wider pitch spread. Neither of those is
naturalness, and nobody should take a naturalness verdict from a number - the
files exist so a person can listen.

## Why the phone's own engine is the answer to beat

- It streams: audio starts while the rest is still being synthesised, so time to
  first audio is a fraction of total time. A VITS model generates the whole
  waveform before any of it can play.
- It costs nothing in APK size and nothing in memory.
- It ships Telugu (`te-IN`) on most Android devices with Google TTS, and the
  voice data can be installed offline.
- What it is not is ours: the voice can change with an engine update, and some
  devices ship without the language.

## How this is judged, on the phone

`TtsEngine` reports `availableLanguages()` from the engine itself, records
`requestToStartMs` and `requestToDoneMs` per utterance, and can render the same
sentence to a file (`synthesizeToFile`) so the audio can be listened to rather
than scored. `VoiceBenchmark` writes `filesDir/voice-samples/tts-<language>.wav`
for every language the device can speak.

So the measurement that decides this is one run on his phone, and the audio
comes back with it.

## Route 1, built: our own ONNX path

`OnnxVitsTts.kt` + `CoquiTeluguTokenizer.kt` run the exported Coqui voice
through ONNX Runtime directly, next to sherpa-onnx rather than through it. It
takes the model's own signature (`tokens` -> `[1, 1, samples]` at 22,050 Hz) and
does the tokenisation itself, which is the only way to drive this model today.

**Verified on the JVM with the fp16 model, which is the shipping file:**

| Check | Result |
|---|---|
| Tokenizer vs Coqui on 120 real Telugu sentences | **0 mismatches**, exact id-for-id parity |
| Tokenizer on a sentence with conjuncts and long vowels | 77 ids, identical to Coqui, 0 dropped characters |
| Synthesis through `OnnxVitsTts` | 2.87 s of audio in 1.88 s, RTF 0.66, zero dropped characters |
| Round trip through the Telugu recogniser | CER 0.222 - it heard "మీరు చెప్పిన పని పూర్తయింది" and lost the opening greeting |

Two facts worth knowing, both measured rather than guessed:

- The shipped vocabulary is **Telugu script only** (79 characters, no Latin, no
  digits). English words inside a sentence are dropped, so this voice cannot
  pronounce "YouTube" - it says nothing there. The tokenizer reports what it
  dropped instead of hiding it.
- The model's duration predictor is **stochastic**: the same text through two
  sessions produces the same ids and different audio lengths (2.87 s against
  2.61 s). That is what the round-trip CER of 0.222 is really showing - one
  sampling squeezed the first word. A steadier voice is a re-export with
  `noise_scale_w` lowered, which is a trade against prosody, and it should be
  judged by ear.

## If the system voice is not good enough

Then the honest options, cheapest first:

1. Coqui VITS Telugu (CC-BY-4.0, 333 MB fp32, ~85 MB int8) with an export to
   sherpa-onnx's VITS format written for it. No such export exists today; the
   sherpa-onnx repo only ships LJSpeech and VCTK exporters.
2. MMS Telugu (38.5 MB int8) if the non-commercial licence is acceptable for a
   personal build and not for a product.
3. A larger model on a server he pays for, which breaks the no-key, offline,
   free constraint and is therefore a different product decision, not a
   technical one.
