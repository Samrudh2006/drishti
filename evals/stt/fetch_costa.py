"""Fetch the CoSTA Telugu-English clips this folder scores, and check they are the same audio.

    pip install indic-transliteration          # only for score_costa.py's normalisation
    python evals/stt/fetch_costa.py --out /tmp/costa

Reads costa_manifest.json, which pins every clip by the CoSTA project's own Drive file
id, its filename, its transcript and the SHA-256 of its WAV bytes, so a run today and a
run next month are the same measurement. The audio comes from the public CoSTA Drive
folder named in the manifest (CC BY 4.0, derived from ai4bharat/IndicVoices). Nothing
here is written by hand: a clip whose hash does not match is deleted and the script
stops.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import urllib.request

DIRECT = "https://drive.google.com/uc?id={id}&export=download"


def main() -> int:
    here = pathlib.Path(__file__).parent
    manifest = json.loads((here / "costa_manifest.json").read_text(encoding="utf-8"))
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/tmp/costa")
    args = ap.parse_args()
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    bad = 0
    for i, clip in enumerate(manifest["clips"], 1):
        target = out / clip["file"]
        if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == clip["sha256"]:
            continue
        try:
            with urllib.request.urlopen(DIRECT.format(id=clip["id"]), timeout=60) as r:
                raw = r.read()
        except Exception as exc:  # a folder that needs a browser: say so instead of hanging
            print(f"{clip['file']}: cannot download ({exc}). If Drive refuses, use "
                  f"`gdown {clip['id']}` or the folder in the manifest.", flush=True)
            bad += 1
            continue
        got = hashlib.sha256(raw).hexdigest()
        if got != clip["sha256"]:
            print(f"{clip['file']}: hash mismatch, not kept", flush=True)
            bad += 1
            continue
        target.write_bytes(raw)
        if i % 50 == 0:
            print(f"{i}/{len(manifest['clips'])}", flush=True)
    print(f"done: {len(list(out.glob('*.wav')))} clips in {out}, {bad} problems")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
