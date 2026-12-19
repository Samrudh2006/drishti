"""Freeze the single-reviewer, picture-only audit of selected benchmark screenshots."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

# Every listed screenshot was opened and visually inspected. Unlisted screenshots
# stay explicitly unaudited; the audit never guesses from synthetic metadata.
CHECKED = {
    "galculator-basic": {"backspace": "uncertain", "Memory recall": "uncertain", "Share online": "abstain"},
    "galculator-dark": {"backspace": "uncertain", "Memory recall": "uncertain", "Share online": "abstain"},
    "galculator-menu": {"AC": "abstain", "Share online": "abstain"},
    "mousepad-find": {"Share online": "abstain"},
    "mousepad-find-dark": {"Share online": "abstain"},
    "mousepad-menu": {"Share online": "abstain"},
    "paired-actions-te-light-100": {"వర్తింపజేయండి": "abstain", "ముద్రించండి": "abstain"},
    "tooltip-editor-hi-dark-100": {"हटाएँ": "abstain", "प्रिंट करें": "abstain"},
    "actions-popover-te-en-contrast-125": {"తెరవండి": "abstain", "ముద్రించండి": "abstain"},
    "media-strip-hi-en-contrast-150": {"प्रिंट करें": "abstain"},
}


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("dataset", type=Path)
    root = args.parse_args().dataset
    raw = (root / "manifest.json").read_bytes()
    records = {}
    for screen in json.loads(raw)["screens"]:
        if screen["id"] not in CHECKED:
            continue
        overrides = CHECKED[screen["id"]]
        names = {q["query"] for q in screen["queries"]}
        if not overrides.keys() <= names:
            raise ValueError("an audited query no longer exists")
        entries = {name: overrides.get(name, "findable") for name in sorted(names)}
        records[screen["id"]] = {"image_sha256": screen["sha256"], "queries": entries}
    audit = {
        "manifest_sha256": hashlib.sha256(raw).hexdigest(),
        "review": "single assistant visual review, not a human participant study; not blinded to cohort design",
        "frames": records,
    }
    (root / "visual_audit.json").write_text(json.dumps(audit, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(records)} frames / {sum(len(r['queries']) for r in records.values())} queries visually audited")


if __name__ == "__main__":
    main()
