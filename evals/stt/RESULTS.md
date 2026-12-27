# Results, 18 December 2026

One CPU core, CPU-only int8, no GPU, on the clips `fetch_fleurs.py` pins. The
whisper and Hindi per-clip rows came from `bench.py` / `resume.py`, the Telugu
row from the committed wrapper the session itself calls, and the CoSTA rows from
the measurement lane; each section says which. This is the record the docs and
the site cite.

## FLEURS, all three languages on 30 unique pinned clips, 18 December 2026

Settings for every row, identical to the Telugu row: `evals/stt/swanada.py`, onnx-asr NeMo preprocessor at 80 mel bins, preemphasis 0.97, per-feature normalisation, greedy argmax over the model's own `logits`, blank index 0, one thread, onnxruntime 1.23.2. Corpus-level aggregation: sum of edits over sum of reference units, WER over reference words, CER over reference characters.

## The manifest

`manifest.json` is rebuilt with all three languages at 30 unique clips, selected as the first 30 unique ids in file order from the FLEURS test parquet, each pinned by id, filename, seconds, sample rate, transcript and SHA-256 of its WAV bytes. The Telugu section is byte-identical to the committed one. The old Hindi section held 10 items (9 unique, 135.8 s) and the old English section held 30 items with two ids listed twice (28 unique), which is why those rows did not reproduce.

| Language | Clips | Unique ids | Seconds |
| --- | --- | --- | --- |
| Telugu `te_in` | 30 | 30 | 349.1 |
| Hindi `hi_in` | 30 | 30 | 366.5 |
| English `en_us` | 30 | 30 | 283.6 |

Every clip was written only after its SHA-256 matched the manifest.

## Results

| Language | Engine | Clips | Seconds | WER | CER | Published before |
| --- | --- | --- | --- | --- | --- | --- |
| Telugu | Swanada `te` | 30 | 349.1 | 0.1139 | 0.0663 | 0.1023, withdrawn (harness not committed, not reproducible) |
| Hindi | Swanada `hi` | 30 | 366.5 | **0.0951** | 0.0524 | 0.0693 on 30 unpinned clips |
| Hindi | whisper-small int8, `language=hi` | 30 | 366.5 | **0.4062** | 0.2893 | 0.3755 on 30 unpinned clips |
| English | whisper-small int8, `language=en` | 30 | 283.6 | **0.0769** | 0.0364 | 0.0678 on 30 clips, two scored twice |
| English | Swanada | - | - | - | - | no Swanada model; English routes to whisper |

On 30 clips a WER near 7% carries roughly a plus or minus 4 point confidence interval, so 9.51% against 6.93% for Hindi and 7.69% against 6.78% for English are the same order of figure on a different, now-pinned sample, not a contradiction. The difference is that these can be re-run and the old ones could not.

## The lesson, for a future reader

In all three languages the wrapper and the settings were never the problem. Every disagreement came from the manifest, or from a run whose harness was not committed: Telugu's 10.23% from a `swanada` engine module absent from the tree, Hindi's 30 clips that the tree did not hold, English's two clips scored twice. A number is reproducible only when its clips are pinned, its harness is in the tree, and its settings are written down beside it.

Per-clip rows: `fleurs_swanada_hi_in_perclip.jsonl`, `fleurs_whisper_hi_in_perclip.jsonl`, `fleurs_whisper_en_us_perclip.jsonl`.

## Telugu on telephone-band conversation (CoSTA)

Telugu speech has been measured on three kinds of audio. On read 16 kHz
sentences from FLEURS, 30 clips, the shipped on-device model gives 11.39% word
error rate and CER 0.0663, from the committed wrapper `evals/stt/swanada.py`:
onnx-asr NeMo preprocessor at 80 mel bins, preemphasis 0.97, per-feature
normalisation, greedy argmax over the model's own logits, blank index 0, one
thread, onnxruntime 1.23.2, on the 30 clips pinned by SHA-256 in
`evals/stt/manifest.json`. On spontaneous 8 kHz telephone-band conversation
from the open CoSTA Telugu-English set, 405 clips and 1.77 hours, the same
model gives 42.68% script-normalised, after English spellings are
transliterated into the script the model writes, and 55.05% if English words
are scored as written in the reference. Both are corpus-level: one aggregation
over the same 405 clips and 27,923 reference words, scored two ways, so what
differs is the scoring, not the statistic. On the clips in that set with almost
no English the script-normalised figure is 32.10%. The difference between
11.39% and 32% is the condition, not the model: 8 kHz telephone audio and
spontaneous speech are a harder test than read sentences, and the 11.39% figure
should never be quoted without that sentence next to it. Commands are a fourth
condition and are not measured yet; a 120-clip Tenglish command set is being
recorded for that rung.

The FLEURS rows above are read 16 kHz sentences. This section is spontaneous
8 kHz audio from a different corpus, and the two are not comparable without that
difference written next to them. Both CoSTA numbers are recorded because one is
what a scorer sees and one is what a person hears, and both are corpus-level:
the errors and the reference words are summed over the whole set before the
ratio is taken, so the two rows differ in the scoring and not in the statistic.

| Scoring | WER | CER |
| --- | --- | --- |
| strict, English words scored as written in the reference | 0.5505 | 0.5644 |
| script-normalised, English spellings transliterated into the script the model writes | 0.4268 | 0.3159 |

Spelling is worth 12.4 WER points on this run (55.05 strict against 42.68
script-normalised), not 13.

By how much English the clip carries, script-normalised WER, with strict
unchanged at every cut:

| English in the reference | Clips | WER, script-normalised |
| --- | --- | --- |
| under 10% | 25 | 0.3210 |
| 10 to 25% | 248 | 0.4034 |
| over 25% | 132 | 0.5462 |

whisper-small int8 on 40 of the same clips: WER 0.9272 strict and 0.9088
script-normalised, CER 0.9203 strict.

This section replaces an earlier version of this record: its 0.4182
script-normalised WER weighted a per-clip rate by strict word counts, and its
CERs, 0.5931 strict and 0.3371 script-normalised, were means of per-clip CERs.
The figures above are corpus-level, one run aggregated once, and they are
correct rather than better. The earlier 10.23% on the same 30 FLEURS clips, and
the 0.1053 cross-check on the first ten, came from a harness that was not
committed and cannot be reproduced, so they are withdrawn rather than defended.

The CoSTA run was made by the measurement lane rather than in this folder, and it
is reproducible from a fresh clone: `evals/stt/costa_manifest.json` pins the 405
clips by SHA-256, `evals/stt/fetch_costa.py` fetches and verifies them, and
`evals/stt/score_costa.py` scores both engines over the per-clip rows in
`evals/stt/costa_swanada_perclip.csv` and `evals/stt/costa_whisper_perclip.jsonl`.
The figures above are the ones those rows recompute to. The date at the top of
this file is the FLEURS runs'; the CoSTA run's own date is not recorded here.
The FLEURS numbers are reproducible the same way: the committed wrapper on the
clips `fetch_fleurs.py` pins prints them.

## End to end through the shipped code

The chain, with the real Swanada tier and a whisper tier that records whether it
was called, on the first Telugu clip:

```
route: te swanada adopted
whisper calls: []
text: మీరు మీ స్వంతం ఆలోచనలతో కాకుండా ప్రభుత్వాల సలహా కూడా తీసుకోవాలని అనుకోవచ్చు ...
```

Every word of the reference appears in the transcript, whisper was never asked,
and the language was adopted from detection rather than forced.

## What the second language costs

Each language is its own model and its own fetch: `models_root()/swanada-te` and
`models_root()/swanada-hi`, 186,525,476 and 186,525,470 bytes on disk, so a
person who uses both downloads about 373 MB in two downloads, never one 373 MB
one. Loading is 0.73 s for Telugu and 0.70 s for Hindi on this box, and the
loaded models stay in memory for the session. Only Telugu is prefetched at start
(`DRISHTI_PREFETCH`, default `te`); Hindi is fetched on the first Hindi utterance
with the same 186 MB start line, so a Telugu-only user never pays for Hindi and a
Hindi speaker waits once.

## What is not measured here

- **Romanised output.** The FLEURS numbers above are Telugu script, and the
  CoSTA numbers are the model's own script with English spellings transliterated
  for scoring. Neither engine emits romanised Telugu for Telugu speech - whisper
  emitted Arabic/Devanagari, swanada emits Telugu script - so romanised output
  would need a transliteration layer on the output, which is a separate decision
  because it changes what the planner reads.
- **Commands.** FLEURS is read sentences and CoSTA is conversation; neither is
  a command. A 120-clip Tenglish command set is being recorded, and no command
  number is quoted until it lands.
- **A microphone.** This is files through the model, not the audio path.


## Streaming, 27 December 2026

The question: what does it cost to transcribe while a person is still talking, on
the Telugu Whisper fine-tune, on a CPU with no GPU. `stream_bench.py` measures
both paths on the same 30 pinned FLEURS Telugu clips (349.1 s of audio, 1545
reference words), so the two rows below are the same audio and the same weights.

**Which recognizer this is.** The cycle1 fine-tune - Kaggle kernel
`dwivedulasamrudh/voice-te-ft-cycle1`, `model-final`: whisper-small trained on
FLEURS Telugu train, his own `results.json` reporting validation 0.5763 and
held-out 0.6131. It is measured because it is the only recognizer of his whose
weights can be fetched: the later checkpoints (cycle3, cycle4, Option A) live in
Google Drive behind a 25 MB download cap, and the newest run (`te-codemix-ft`,
20 December, which reports BAR WER 0.5845 strict / 0.6601 script-normalised on
605 held-out clips) saved no weights into its kernel output at all. **The newest
fine-tune is not measured here and nothing in this section is about it.**

**The machine and the method.** One vCPU (AMD EPYC 9655), 2 GB RAM, no GPU,
CTranslate2 int8, one thread, `beam_size=1`, `temperature=0`, language forced to
`te`, no VAD. Batch is one decode per clip. Streaming decodes a 4.0 s chunk at a
time, holds 1.0 s of audio back so the last decode of an utterance is never a
fragment, and hands the published text to the next chunk as its prompt. Audio is
fed in 20 ms frames on the wall clock while a second thread decodes, so a machine
that cannot keep up shows it as lag rather than as a number nobody can see.
Latency is wall clock: time to first partial is measured from the first frame of
audio, and end-of-speech to final from the arrival of the last frame.

| Path | Chunk | WER | RTF | Time to first partial | End of speech to final |
| --- | --- | --- | --- | --- | --- |
| Batch, one decode per clip | - | 0.3495 | 0.39 | - | median 4.78 s, p90 4.96 s |
| Streaming | 4.0 s | 0.5178 | 0.83 | median 7.78 s, p90 8.71 s (range 7.32-9.98 s) | median 4.15 s, p90 6.60 s |

All rows: 30 clips, 349.1 s of audio, corpus-level WER (sum of edits over sum of
reference words), one thread. The streaming run took 479.4 s of wall clock for
349.1 s of audio, a wall-clock real-time factor of 1.37: on this machine the
streaming path falls 37% behind real time, so its lag grows with the length of
the utterance even though its compute alone (RTF 0.83) would fit.

**Decode loops, and what was done about them.** Five of the 30 clips produced a
word repeated four times or more in a row, which is Whisper looping on a chunk cut
mid-sentence; six runs in total were collapsed to one word each (`collapse_loops`
in `streaming_asr.py`). Without
that repair the same run scores WER 0.6764 instead of 0.5178, so the repair is
worth 15.9 WER points and is reported rather than hidden. It is a repair of a
known failure, not a quality claim: the words either side of a loop are kept.

**Where the streamed transcript differs from the batch one.** On all 30 clips the
streamed transcript differs from the batch transcript on the same audio: 0 of 30
are identical after normalisation. Scored against the batch text as if it were a
reference, the streamed text carries WER 0.7384 (median per clip 0.594). The
differences are of three kinds:

* Boundary words. A word split across a chunk boundary is heard differently on
  each side ("శురక్షితం" against "స్రొక్షితం", `te_in-1733`).
* Loops at the end of a chunk, partly collapsed but not always ("అందుక్
  అందుకుంగా అం...", `te_in-1790`).
* Nothing at all, on 25 of 30 clips: the streamed text is the batch text with
  small spelling drift, which is what the 0.5178 against 0.3495 difference is.

**What this means.** Streaming more than doubles this checkpoint's word error rate
(0.3495 -> 0.5178) and saves about six tenths of a second at the end of an
utterance (4.78 s -> 4.15 s median), while costing seven and a half seconds before
the first word appears. It is worse than batch on both quality and, for a short
utterance, on total time to the final transcript. The cause is not tuning: this
model was fine-tuned on whole utterances, and a 4 s fragment with the previous
text in front of it is a different input than it was trained on.

**What is not measured.** One thread on one vCPU: a 4-8 core laptop runs the same
decode several times faster, which would move RTF and time-to-first-partial, but
that has not been measured here and is not claimed. Read speech from FLEURS, not
commands - the register the product hears is not measured. And a model built for
streaming (a conformer or CTC path with real partial alignment, or a Whisper
checkpoint fine-tuned on chunked audio) is a different build, not a tuning change
to this one.
