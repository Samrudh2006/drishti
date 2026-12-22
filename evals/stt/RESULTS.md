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


## Streaming, 22 December 2026

The question this section answers: what does it cost to transcribe while a person
is still talking, on the fine-tuned Telugu Whisper checkpoint, on a CPU with no
GPU. Measured with `stream_bench.py` on the same 24 of the 30 pinned FLEURS
Telugu clips (291.7 s of audio, 1315 reference words), so both rows below are the
same audio and the same model.

The model is his own cycle1 fine-tune (`voice-te-ft-cycle1`, `model-final` on
Kaggle: whisper-small, FLEURS Telugu train, validation WER 0.5763, held-out
0.6131 on his 100-clip eval), converted to CTranslate2 int8. The machine is one
vCPU (AMD EPYC 9655), 2 GB RAM, no GPU, one thread, `compute_type=int8`,
`beam_size=1`, `temperature=0`, language forced to `te`.

| Path | Chunk | WER | RTF | Time to first partial | End of speech to final |
| --- | --- | --- | --- | --- | --- |
| Batch (one decode per clip) | - | 0.3506 | 0.38 | - | median 4.78 s, p90 4.93 s |
| Streaming | 4.0 s | 0.7262 | 0.93 | median 6.97 s, p90 7.51 s | median 4.25 s, p90 6.98 s |

Both rows: 24 clips, 291.7 s of audio, corpus-level WER (sum of edits over sum of
reference words), one thread. Streaming was fed at the speed it was spoken, in
20 ms frames on the wall clock, while a second thread decoded; the wall clock
over the whole run was 402 s for 292 s of audio, so the streaming path fell
behind real time by 38% on this machine.

**What the numbers say.** Chunked streaming more than doubles the word error rate
of this checkpoint (0.3506 -> 0.7262) and buys almost nothing in the one latency
that matters at the end of an utterance: 4.25 s against 4.78 s. It is worse than
batch on both counts, because a 4 s chunk is not what the model was fine-tuned
on: it hears a sentence fragment with no audio before it and, with the previous
text as its prompt, sometimes keeps generating that fragment instead of stopping
(it repeats words: see the 1.68-2.51 WER clips). A 2.0 s chunk was tried first
and was worse still: one clip decoded to a repeating loop and scored WER 1.27.

**Why the chunk is not smaller and the overlap is not audio.** Two costs are
measured here rather than assumed. A decode of a 4 s window costs 2.6 s on this
CPU, and a 2 s window 1.8 s: Whisper runs a 30 s mel frame whatever the audio
length, so short chunks are cheap only relative to long ones, and a decode every
second is 1.8 s of compute per second of audio before anything else. Word-level
timestamps, which is what a re-decoded audio overlap needs to cut the replayed
words off the new hypothesis, cost 3-4x a plain decode (4 s window: 2.6 s ->
10.1 s). So the streaming path overlaps text - the published text is the next
chunk's prompt - and not audio.

**What is not measured, and what would change the answer.** These numbers are one
thread on one vCPU. A laptop with 4-8 cores runs the same decode several times
faster, which moves RTF and time-to-first-partial, and would make a smaller chunk
affordable; that has not been measured here and is not claimed. A real streaming
decoder (a model trained for it, or a conformer/CTC path with real partial
alignment) is a different build, not a tuning change to this one. And this is read
speech from FLEURS; commands, the register the product actually hears, are not
measured.
