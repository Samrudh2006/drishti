"""One licence file, and the upstream notice that has to travel with the code.

The repository used to carry four licence-ish files at its root. There is one now,
and the MIT licence requires the upstream copyright and permission notice to stay
with the code derived from it, so the test checks both halves are present and that
the separate files are gone.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_one_licence_file_holds_both_notices() -> None:
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "Copyright (c) 2026 Samrudh Dwivedula" in text
    assert "Portions derived from upstream (MIT)" in text
    assert "Copyright (c) 2026 Freefall contributors" in text
    assert "Permission is hereby granted, free of charge" in text


def test_the_separate_licence_files_are_gone() -> None:
    for name in ("LICENSE-DRISHTI", "LICENSE-freefall", "freefall-MIT.txt", "NOTICE"):
        assert not (ROOT / name).exists(), name


def test_the_attribution_record_survives_under_docs() -> None:
    text = (ROOT / "docs" / "ATTRIBUTION.md").read_text(encoding="utf-8")
    assert "027b9aa6bb363acadb06f3843113fe5f9ee093ae" in text
    assert "Apache-2.0" in text
