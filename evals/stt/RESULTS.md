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

## English, 30 clips

Same harness, same box, 286.1 s of audio, the model English ships on:

| Engine | Clips | Audio | WER | CER | RTF | Per utterance |
| --- | --- | --- | --- | --- | --- | --- |
| whisper-small, `language="en"` | 30 | 286.1 s | 0.0678 | 0.0336 | 0.41 | 3.6 s |

Its worst clips were 0.33 and 0.20; most were clean. This is why the docs no
longer say English is "exact": 6.8% on read sentences is a good recogniser, and a
stranger will hold the word "exact" to something no recogniser is.

## The three languages, same harness

| Language | Model that takes it | Clips | WER |
| --- | --- | --- | --- |
| English | whisper-small | 30 | 0.0678 |
| Hindi | swanada `hi` | 30 | 0.0693 |
| Telugu | swanada `te` | 30 | 0.1023 |

## Hindi, 30 clips

Run the night of 18 December, after the first five-clip look, because a Hindi
figure resting on three finished clips is the kind of thing that gets quoted as
if it were solid. Same harness, same box, the same 30 clips for both engines
(376.9 s of audio):

| Engine | Clips | Audio | WER | CER | RTF | Per utterance |
| --- | --- | --- | --- | --- | --- | --- |
| whisper-small, `language="hi"` | 30 | 376.9 s | 0.3755 | 0.2619 | 1.19 | 14.3 s |
| swanada `hi`, studio int8 | 30 | 376.9 s | **0.0693** | 0.0468 | 0.07 | 0.92 s |

The five-clip look that prompted this run gave the Indic model 0.0415, which was
too good: the 30-clip number is 0.0693, and that is the one the docs and the site
quote. Whisper's worst clips are the same shape as its Telugu failure - one came
back at 0.80 word error rate in the wrong script - and its best are close to
perfect, which is why a small sample flatters or damns it depending on which
clips land in it.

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
