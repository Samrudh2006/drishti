# Fine-tuning Dolphin on Telugu, so the phone's recogniser becomes his model

This is the plan for replacing Dolphin's Telugu with a model trained on his own
data. It exists because the shipped recogniser (Dolphin base, Apache-2.0) is
already better at Telugu than the whisper-small fine-tune, and the fastest way
to a model that beats it is to start from a model that can already do Telugu
rather than from a model that cannot.

Nothing here has been started. This is what the work is, and what it costs.

## What exists today

Verified by reading the released files, not assumed:

- **Weights and training configuration**: `DataoceanAI/dolphin-base` on
  Hugging Face ships `base.pt`, `config.yaml`, `train.yaml`, `feats_stats.npz`,
  `bpe.model`, `units.txt`. Licence **Apache-2.0** on both the weights and the
  code repository, so derivative weights are allowed; the notice has to travel
  with them.
- **Model code**: the model definition module inside that project's repository in the repo is the complete torch module,
  including global CMVN loading and the joint CTC/attention forward. `search.py`
  and `tokenizer.py` are there too.
- **`train.yaml` is a full ESPnet training config**: `e_branchformer` encoder,
  `transformer` decoder, `ctc: ctc` with blank id 0, 80-mel frontend
  (25 ms / 10 ms, 16 kHz), global MVN from `feats_stats.npz`, SpecAugment,
  speed perturb, `no_time_idx: 3`, `remove_punctuation: true`.
- **What does not exist**: a training loop. The repository is inference only
  (28 files, no trainer, no recipe). There is also **no ONNX exporter** in
  sherpa-onnx for this family - that conversion was done privately.

So the missing pieces are engineering, not research.

## The ONNX target

Read from `sherpa-onnx/csrc/offline-dolphin-model.cc`. A converted model must
have exactly this shape or sherpa-onnx will not load it:

| Item | Requirement |
|---|---|
| Input 0 | `features`, float32, shape `[B, T, 80]` |
| Input 1 | `features_length`, int64, shape `[B]` |
| Output | CTC logits, float32, `[B, T, V]` (V = vocab size) |
| Metadata `vocab_size` | int |
| Metadata `mean` | float[80], the global CMVN mean from `feats_stats.npz` |
| Metadata `invstd` | float[80], the global CMVN inverse std |
| Subsampling | 4 (fixed in the C++ side) |
| `tokens.txt` | `units.txt` order, one token and its id per line |

The CMVN lives in the ONNX metadata rather than in a separate file, which is
why a plain `torch.onnx.export` is not enough: the exporter has to write the
metadata too.

## Steps

1. **Environment.** torch CPU on this machine for the export work; training on
   Kaggle 2xT4 from his existing account. `requirements.txt` in the Dolphin repo
   lists `torch_complex` and `librosa`, both needed to import `model.py`.
2. **Data.** The Telugu set already used for the whisper cycles: Kathbath
   Telugu + IndicVoices Telugu, 16 kHz, filtered as before (1.5-20 s, transcript
   >= 3 characters, IndicVoices only excellent/good/correct). It is already in
   the private Kaggle dataset `voice-data-te-subset`, so nothing new has to be
   gathered and no new licence has to be cleared.
3. **Transcript format.** Dolphin's text is prefixed with prompt tokens:
   `<lang><region><asr>` then the transcript, with `<na>`/`<nospeech>`/
   `<nopunc>`/`<itn>` available as task switches (`train.yaml` uses
   `no_time_idx: 3`). For Telugu that is `<te><IN><asr>`. Getting this wrong is
   the single most likely cause of a fine-tune that trains but decodes badly,
   so the first milestone is reproducing the base model's own output on a held
   out clip by feeding it this prefix through the released inference code.
4. **Train.** Load `base.pt` into the released module, keep both heads, freeze
   nothing, and use the schedule from `train.yaml`: batch by frames (static 16,
   max 3000 frames), SpecAugment, speed perturb, LR around 1e-5 with warmup.
   A 0.1 B model on roughly 16 k utterances is hours on 2xT4, not days.
5. **Evaluate with the shipped instrument.** `Cer.kt` on the same FLEURS Telugu
   clips that produced Dolphin's 0.258. Not a new metric, not a new clip set:
   the comparison has to be against the number the product was chosen on.
6. **Export.** Write the exporter against the target above: wrap the encoder and
   the CTC head, export with two inputs, then attach `vocab_size`, `mean` and
   `invstd` as ONNX metadata. Quantize to int8 and re-run the same clips through
   sherpa-onnx to confirm the int8 file scores the same as the torch model.
7. **Ship.** Add one engine to `voice_config.json` with `family: dolphin_ctc`
   and the two paths, and point `routing.te` at it. No Kotlin changes; that is
   what the seam is for.

## Cost, honestly

- Training loop, Dolphin-format data loader, exporter, quantizer and the
  round-trip validation: **3 to 5 focused days of engineering**.
- Training itself: hours per run on 2xT4, and likely several runs.
- So: **days to weeks**, not a weekend, and the result is only worth shipping if
  it beats 0.258 on the same clips.

## Why it is worth doing anyway

- It is his data on a model that already speaks Telugu, which is the shortest
  path from "his fine-tune is not on the phone" to "it is".
- The current build has no language prior at all (see the script-drift note in
  `README-VOICE.md`): the CTC branch is decoded without Dolphin's language
  prompt tokens, so the shared multilingual vocabulary drifts into the wrong
  script on hard words. Fine-tuning on Telugu with a consistent `<te><IN><asr>`
  prefix is the most direct way to make Telugu output stable, and that is a
  testable hypothesis, not a promise.

## Rules that still apply

- Apache-2.0 notice travels with any redistributed weights.
- Only licence-clear audio. No movie or song audio, however much it would help.
- Every number quoted comes from `Cer.kt` on the same clips, on a device or in
  the benchmark, never from a training log.
