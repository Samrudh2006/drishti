# Results, 18 December 2026

One CPU core, CPU-only int8, no GPU, on the clips `fetch_fleurs.py` pins. Full
per-clip rows came from `bench.py` / `resume.py`; this is the record the docs and
the site cite.

## Telugu, the shipped model against the Indic tier

| Engine | Clips | Audio | WER | CER | RTF | Per utterance | Load | Output script |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| whisper-small, `language="te"` | 2 | 23.8 s | 0.96, 0.87 | 0.98, 0.91 | 8.1, 5.8 | 82.2 s, 78.8 s | 1.4 s | Arabic and Devanagari, no Telugu letters |
| swanada `te`, studio int8 | 30 | 349.1 s | **0.1023** | 0.0685 | 0.08 | 0.95 s | 0.73 s | Telugu script |

The two whisper clips are the first two of the 30 in the manifest, so the same
audio is in both rows. whisper was stopped at two clips on purpose: at 5.8-8.1
seconds of compute per second of audio, 30 clips is over half an hour on this
box, and the two that finished already show the failure completely - the output
was Arabic and Devanagari script for Telugu speech, at word error rate 0.87 and
0.96. Its per-utterance times (78-82 s for a 10-14 s sentence) are also the
product answer: a person waiting 80 seconds for a sentence has no assistant.

On the first 10 clips (131.8 s), the subset whisper was measured on, swanada
gives WER 0.1053. So the comparison is not an artefact of which clips each
engine saw.

Model size on disk: 186,525,476 bytes for Telugu (185,992,342 model + 527,364
head + 3,077 vocabulary + 2,666 config + 27 adapter list), fetched once and
checked against the SHA-256s in `src/drishti/voice/swanada.py`. Every hash matched
the pinned value when downloaded on 18 Dec 2026.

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

- **English and Hindi, on the tier they ship with.** Measured the same way, on
  the same clips, because the site claims "exact" and "correct" and a claim like
  that should be checked: whisper-small on 5 English clips gave WER 0.000, 0.000,
  0.091, 0.095 and 0.125 (0.08 over the set) at RTF 0.4, and English stays where
  it is. On Hindi the same model gave WER 0.375, 0.886 and 0.973 on the three
  clips that finished, one of them in Korean and Tamil script. The Swanada Hindi
  model on the same five clips gave WER 0.0415 at RTF 0.08. So the shipped
  sentence "Hindi comes out correct" does not hold on real Hindi audio at this
  sample size, and Hindi now routes to the Indic tier as well. Five clips shows
  which model hears Hindi; it is not a product number, and no page quotes 0.0415
  as one.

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
