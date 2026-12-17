"""One MIT licence, and the upstream notice that has to travel with the code.

The MIT licence requires the upstream copyright and permission notice to stay with
the code derived from it. It does not say where that notice lives, and the two
arrangements are not equal in one respect: a LICENSE file with a second notice
appended is no longer a standard MIT file, so GitHub's detector reads it as
"Other" rather than MIT. The repository therefore keeps the two apart - LICENSE is
pure MIT and is the file a detector reads, NOTICE carries the upstream text
verbatim - and these tests pin that arrangement rather than the earlier one.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

MIT_BODY = (
    "Permission is hereby granted, free of charge, to any person obtaining a copy",
    "The above copyright notice and this permission notice shall be included in all",
    'THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND',
)


def test_the_licence_is_pure_mit_and_names_him() -> None:
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in text
    assert "Copyright (c) 2026 Samrudh Dwivedula" in text
    for line in MIT_BODY:
        assert line in text, line


def test_the_licence_carries_no_upstream_text() -> None:
    """The whole reason for the split: a second notice in LICENSE stops it reading as MIT."""
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "Portions derived from upstream" not in text
    assert "Copyright (c) 2026 Freefall contributors" not in text
    assert text.count("Permission is hereby granted") == 1, (
        "two MIT texts in one file is the arrangement that made GitHub answer NOASSERTION"
    )


def test_the_notice_keeps_the_upstream_text_verbatim() -> None:
    text = (ROOT / "NOTICE").read_text(encoding="utf-8")
    assert "Copyright (c) 2026 Freefall contributors" in text
    for line in MIT_BODY:
        assert line in text, line


def test_the_attribution_record_survives_under_docs() -> None:
    text = (ROOT / "docs" / "ATTRIBUTION.md").read_text(encoding="utf-8")
    assert "027b9aa6bb363acadb06f3843113fe5f9ee093ae" in text
    assert "Apache-2.0" in text
    # The record has to say which file carries the notice now, or a reader looking
    # for the upstream licence finds a MIT file that is only ours.
    assert "NOTICE" in text
