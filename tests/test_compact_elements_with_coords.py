"""Compact element rendering keeps exact center [x,y] coordinates and drops noise."""

from __future__ import annotations

import re

from drishti.structure.elements import Element, Rect, Snapshot


def _notepad_elements() -> list[Element]:
    return [
        Element(eid="", role="pane", name="", rect=Rect(166, 227, 686, 486), depth=1),
        Element(eid="", role="document", name="Text editor", rect=Rect(166, 227, 686, 486), depth=2),
        Element(eid="Tabs", role="tab", name="", rect=Rect(206, 162, 287, 32), depth=3),
        Element(eid="", role="button", name="Headings", rect=Rect(373, 194, 57, 32), depth=3),
        Element(eid="", role="button", name="Lists", rect=Rect(430, 194, 57, 32), depth=3),
        Element(eid="", role="button", name="Bold (Ctrl+B)", rect=Rect(486, 194, 32, 32), depth=3),
        Element(eid="", role="button", name="Italic (Ctrl+I)", rect=Rect(518, 194, 32, 32), depth=3),
        Element(eid="", role="button", name="Settings", rect=Rect(814, 194, 30, 32), depth=3),
        Element(eid="PrivacyTeachingTip", role="window", name="", rect=Rect(0, 0, 0, 0), depth=3),
        Element(eid="PsDownloadLightTeachingTip", role="pane", name="Local AI model", rect=Rect(0, 0, 0, 0), depth=3),
        Element(eid="ContentTextBlock", role="text", name="0 characters", rect=Rect(271, 721, 66, 16), depth=3),
        Element(eid="", role="button", name="Minimize", rect=Rect(710, 154, 48, 30), depth=2),
        Element(eid="", role="button", name="Maximize", rect=Rect(758, 154, 47, 30), depth=2),
        Element(eid="", role="button", name="Close", rect=Rect(806, 154, 48, 30), depth=2),
    ]


def test_render_compact_filters_noise_and_keeps_exact_centers() -> None:
    snap = Snapshot(_notepad_elements())
    text = snap.render_compact()
    lines = text.splitlines()
    assert lines, "render_compact returned empty output"
    line_re = re.compile(r'^#\d+ "[^"]+" \[\d+,\d+\]$')
    for line in lines:
        assert line_re.match(line), f"bad compact element line: {line!r}"
    # Exact center of Rect(166, 227, 686, 486) is (509, 470).
    assert '#1 "Text editor" [509,470]' in lines
    assert "PrivacyTeachingTip" not in text
    assert "Local AI model" not in text
    assert "0 characters" not in text
    assert "|" not in text
    # Well under the 300-450 token budget.
    est_tokens = (len(text) + 3) // 4
    assert est_tokens <= 450, f"compact table too large: {est_tokens} est tokens"
