"""The OCR language packs this build carries: fetch them, or check the ones here.

    python scripts/fetch_tessdata.py           # download the three packs from upstream
    python scripts/fetch_tessdata.py --check   # verify the copies in the tree

Why a script and not a build step: the packs are committed, so a build needs no network
and two builds of the same commit read a screen the same way. This exists so that
"unmodified upstream" is a claim anyone can re-check, and so a deliberate upgrade is one
command plus a re-run of `evals/indic_ocr/` rather than a hand-download.

Apache-2.0 (tessdata_fast). The licence is committed beside the packs.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
PACKS = HERE / "src" / "drishti" / "structure" / "tessdata"

# Pinned: the file, its size and its SHA-256, as published at tessdata_fast `main`.
# A pack that does not match this is a different reader, and the measured numbers in
# structure/ocr.py and evals/indic_ocr/RESULTS.md were taken with these.
FILES = {
    "eng.traineddata": (4_113_088, "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"),
    "hin.traineddata": (1_122_751, "4c73ffc59d497c186b19d1e90f5d721d678ea6b2e277b719bee4e2af12271825"),
    "tel.traineddata": (2_769_654, "d10691fddd5b67802e1c12800ebb321d3b8bcd8d24a2ac3ff206f93188c04ab5"),
}
URL = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/{name}"
LICENCE_URL = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/LICENSE"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check() -> int:
    failures = 0
    for name, (size, sha) in sorted(FILES.items()):
        path = PACKS / name
        if not path.is_file():
            print(f"missing  {name}")
            failures += 1
            continue
        actual, got = path.stat().st_size, digest(path)
        if (actual, got) == (size, sha):
            print(f"ok       {name}  {actual} bytes")
        else:
            print(f"changed  {name}  {actual} bytes {got}")
            failures += 1
    return 1 if failures else 0


def fetch() -> int:
    PACKS.mkdir(parents=True, exist_ok=True)
    for name, (size, sha) in sorted(FILES.items()):
        print(f"fetching {name}", flush=True)
        with urllib.request.urlopen(URL.format(name=name), timeout=120) as response:
            payload = response.read()
        if len(payload) != size or hashlib.sha256(payload).hexdigest() != sha:
            print(f"  upstream is not the pinned file: {len(payload)} bytes, sha256 {hashlib.sha256(payload).hexdigest()}")
            return 1
        (PACKS / name).write_bytes(payload)
    with urllib.request.urlopen(LICENCE_URL, timeout=60) as response:
        (PACKS / "LICENSE").write_bytes(response.read())
    return check()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="verify the packs in the tree, fetch nothing")
    args = parser.parse_args()
    return check() if args.check else fetch()


if __name__ == "__main__":
    sys.exit(main())
