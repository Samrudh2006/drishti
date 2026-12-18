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
                path.write_bytes(raw)
                digest = hashlib.sha256(raw).hexdigest()
                if digest != item["wav_sha256"] or row["transcription"] != item["transcription"]:
                    print(f"MISMATCH {item['file']}: the dataset changed under this manifest")
                    bad += 1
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
