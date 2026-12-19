"""Fetch the FLEURS subset this folder measures against, and check it is the same audio.

The manifest pins every clip by the dataset's own id, its transcript and the SHA-256
of its WAV bytes, so a run today and a run next month are the same measurement.

    python evals/stt/fetch_fleurs.py --out /tmp/fleurs

Downloads three files (about 1 GB) from the Hugging Face export of google/fleurs
(CC-BY-4.0), keeps the first N rows per language by the dataset's own `id` column,
writes them under <out>/audio/ and refuses to continue if a hash does not match.
The audio is the dataset's own bytes: 16 kHz mono, 32-bit float.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import struct
import urllib.request

PARQUET = "https://huggingface.co/datasets/google/fleurs/resolve/refs%2Fconvert%2Fparquet/{lang}/test/0000.parquet"


def as_pcm16(raw: bytes) -> bytes:
    """The same audio as a 16-bit PCM WAV. Float samples are clipped, not scaled twice."""
    import numpy as np

    i = raw.find(b"data")
    body = raw[i + 8:i + 8 + struct.unpack("<I", raw[i + 4:i + 8])[0]]
    samples = np.frombuffer(body, dtype="<f4")
    pcm = np.clip(samples, -1.0, 1.0)
    pcm = (pcm * 32767).astype("<i2").tobytes()
    header = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(pcm), b"WAVE", b"fmt ", 16, 1, 1,
                         16000, 32000, 2, 16, b"data", len(pcm))
    return header + pcm


def wav_shape(raw: bytes) -> tuple[int, int, int, int]:
    assert raw[:4] == b"RIFF" and raw[8:12] == b"WAVE", raw[:12]
    i = raw.find(b"fmt ")
    tag, channels, rate, _byte_rate, _align, bits = struct.unpack("<HHIIHH", raw[i + 8:i + 24])
    j = raw.find(b"data")
    return tag, channels, rate, struct.unpack("<I", raw[j + 4:j + 8])[0]


def main() -> int:
    here = pathlib.Path(__file__).parent
    manifest = json.loads((here / "manifest.json").read_text(encoding="utf-8"))
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/tmp/fleurs")
    ap.add_argument("--parquet-dir", default="", help="reuse already downloaded parquet files")
    ap.add_argument("--language", default="", help="fetch one language only, e.g. te_in")
    args = ap.parse_args()
    out = pathlib.Path(args.out)
    (out / "audio").mkdir(parents=True, exist_ok=True)

    import pyarrow.parquet as pq  # the only dependency: pip install pyarrow

    bad = 0
    for lang, spec in manifest["languages"].items():
        if args.language and lang != args.language:
            continue
        source = pathlib.Path(args.parquet_dir) / f"{lang}.parquet" if args.parquet_dir else out / f"{lang}.parquet"
        if not source.exists():
            print(f"downloading {lang} ...", flush=True)
            urllib.request.urlretrieve(PARQUET.format(lang=lang), source)
        want = {item["id"]: item for item in spec["items"]}
        found = 0
        for batch in pq.ParquetFile(source).iter_batches(
                batch_size=40, columns=["id", "audio", "transcription"]):
            for row in batch.to_pylist():
                item = want.get(row["id"])
                if item is None:
                    continue
                raw = row["audio"]["bytes"]
                tag, channels, rate, size = wav_shape(raw)
                assert (channels, rate) == (1, 16000), (channels, rate)
                path = out / item["file"]
                path.parent.mkdir(parents=True, exist_ok=True)
                digest = hashlib.sha256(raw).hexdigest()
                if digest != item["wav_sha256"] or row["transcription"] != item["transcription"]:
                    # The parquet holds every id twice and the two copies are not always
                    # the same bytes: id 1729 has one copy that matches this manifest and
                    # one that does not. Writing the first row and then the second made the
                    # file right and the run red, which is the worst of both. Only bytes
                    # that match are written; a copy that does not is counted and skipped.
                    print(f"skipped a copy of {item['file']} that does not match the manifest", flush=True)
                    continue
                # The hash above is of the dataset's own bytes, and that is what the manifest
                # pins. What gets written is PCM16: FLEURS ships IEEE float (format 3) and the
                # brain's reader takes the formats the `wave` module does, so a float file
                # reached it as "unknown format: 3" and nothing was transcribed. Converting
                # here keeps the manifest check honest and hands the brain a file a person
                # could have recorded.
                path.write_bytes(as_pcm16(raw) if tag == 3 else raw)
                found += 1
                if found == len(want):
                    break
            if found == len(want):
                break
        print(f"{lang}: {found}/{len(want)} clips, {sum(i['seconds'] for i in spec['items']):.0f} s", flush=True)
        if found != len(want):
            bad += 1
    print("ok" if not bad else f"{bad} language(s) did not match the manifest")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
