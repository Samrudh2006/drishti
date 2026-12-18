# Results, 18 December 2026

One CPU core, CPU-only int8, no GPU, on the clips `fetch_fleurs.py` pins. Full
per-clip rows came from `bench.py` / `resume.py`; this is the record the docs and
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

## What is not measured here

## What the second language costs

Each language is its own model and its own fetch: `models_root()/swanada-te` and
`models_root()/swanada-hi`, 186,525,476 and 186,525,470 bytes on disk, so a
person who uses both downloads about 373 MB in two downloads, never one 373 MB
one. Loading is 0.73 s for Telugu and 0.70 s for Hindi on this box, and the
loaded models stay in memory for the session. Only Telugu is prefetched at start
(`DRISHTI_PREFETCH`, default `te`); Hindi is fetched on the first Hindi utterance
with the same 186 MB start line, so a Telugu-only user never pays for Hindi and a
Hindi speaker waits once.
- **Romanised Telugu (Tenglish).** No open corpus of Tenglish speech with
  transcripts was found, so nothing here measures it. What is known from these
  runs: neither engine emits romanised Telugu for Telugu speech - whisper emitted
  Arabic/Devanagari, swanada emits Telugu script - so romanised output would need
  a transliteration layer on the output, which is a separate decision because it
  changes what the planner reads.
- **Commands.** FLEURS is read sentences. The product hears commands.
- **A microphone.** This is files through the model, not the audio path.

