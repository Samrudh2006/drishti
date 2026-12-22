# Speech recognition, measured on real audio

This is the harness behind the sentence in the docs and on the site that says what
Telugu speech costs and what it gets. The whisper and Hindi numbers in
`RESULTS.md` came out of `bench.py` on the clips `fetch_fleurs.py` puts on disk,
and nothing here is estimated. The Telugu row came from the committed wrapper
the session itself calls, and the CoSTA section records a measurement made
outside this folder; both sections of `RESULTS.md` say so.

## What it measures

Word error rate and character error rate of one recogniser on real human speech,
plus its speed (RTF: seconds of compute per second of audio) and the script its
output is actually in. The script share is what caught the shipped failure: on
Telugu, whisper-small did not return slightly wrong Telugu words, it returned
Arabic and Devanagari ones.

## The audio, and why this audio

`manifest.json` pins 30 Telugu, 10 Hindi and 10 English sentences from the test
split of `google/fleurs` (CC-BY-4.0, read speech, one sentence per clip, about
349 s of Telugu). Each clip is pinned by the dataset's own id, its transcript and
the SHA-256 of its WAV bytes, so a rerun measures the same audio and
`fetch_fleurs.py` refuses to continue if the dataset changed underneath.

It is read speech, not commands. That is a real limit: the product hears
"open the settings window", and FLEURS hears a news sentence. It was chosen
because it is open, transcript-paired and pinnable by hash, which is what a rerun
needs, and a number on the wrong register beats no number.

## Running it

```sh
pip install pyarrow numpy
python evals/stt/fetch_fleurs.py --out /tmp/fleurs
cd /tmp/fleurs

# the shipped model, on Telugu, as the session calls it (language forced to te)
python /path/to/evals/stt/bench.py --engine whisper-small --lang te_in --out /tmp/whisper-te.json

# the Indic tier
python /path/to/evals/stt/bench.py --engine swanada --lang te_in \
    --swanada-dir ~/.drishti/models/swanada-te --out /tmp/swanada-te.json
```

`resume.py` does the same thing with a time budget and appends one JSON line per
utterance, so a slow model can be measured across several sittings without
losing what it finished. whisper-small on one CPU core needs 7-8 s of compute per
second of Telugu audio, which is why that exists.

`bench.py --engine whisper-small-detect` runs whisper with no language hint,
which is what the session did before anything set the language.

## The rules

- Reports and the audio stay out of Git, as `evals/README.md` says for the rest
  of this folder. `RESULTS.md` is the short record the docs cite, not a report.
- A number is only written down if `bench.py` printed it. Nothing is transcribed
  by hand, and nothing synthetic is scored.
- One normalisation, in `score.py`: NFKC, lowercase, punctuation to spaces,
  collapse whitespace. It is applied to the reference and the hypothesis alike.
- The reference is the dataset's `transcription` field (punctuation-stripped),
  not `raw_transcription`.

## The dataset holds every id twice, and the copies are not always the same

The parquet export has 647 rows and 350 ids: each id appears twice, and for at least one
of them the two copies are different bytes. `fetch_fleurs.py` used to write the first copy
and then the second, so the file on disk was whichever came last and a run could print
MISMATCH for the copy it had already overwritten - a green file and a red run, which is
the worst of both.

It now writes only the copy whose SHA-256 matches `manifest.json`, names a copy that does
not match and skips it, and reports `ok` when every clip has a matching copy. Id 1729 is
the one that shows it: one copy matches this manifest and one does not. The manifest is the
authority, and no file whose bytes disagree with it is written.

`stream_bench.py` measures the streaming path against the batch one on the same
pinned clips: time to the first partial transcript, time from the end of speech
to the final transcript, real-time factor, and word error rate for both. It feeds
the clip in 20 ms frames on the wall clock while a second thread decodes, so a
machine that cannot keep up shows it as growing lag. The numbers are in the
streaming section of `RESULTS.md`, with the machine and the chunk size beside
them.
