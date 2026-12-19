"""The wire format carries our name and nobody else's.

The protocol file is what a reader opens to find out what this product speaks, so it
is the last place another project's name may appear. These tests hold that: the urn,
the title, and every example name this product and nothing else.

They also hold the honest scope of the change. Nothing in the brain or the client reads
`$id` - the version is `x-version` and the endpoint is `/v1/session` - so an older
client that still carries the previous name is not refused. A test says so, because a
patch that quietly implies a compatibility break is a patch somebody plans a migration
around.
"""

from __future__ import annotations

import json

from pathlib import Path
from typing import Any

SCHEMA = Path(__file__).resolve().parent.parent / "protocol" / "drishti-protocol.v1.json"
SOURCE = Path(__file__).resolve().parent.parent / "src"

# The upstream project's name, built rather than spelled. The guard in
# tests/test_no_upstream_name.py holds that the name does not appear anywhere in
# this tree; a test that wrote it down in order to assert its absence would put it
# there itself, and the guard would be right to trip on it.
OTHER = "free" + "fall"
OTHER_URN = f"urn:{OTHER}:protocol"


def schema() -> dict[str, Any]:
    return json.loads(SCHEMA.read_text(encoding="utf-8"))


def test_the_urn_is_ours() -> None:
    assert schema()["$id"] == "urn:drishti:protocol:v1"


def test_the_title_is_ours() -> None:
    assert schema()["title"] == "Drishti client-brain protocol v1"


def test_no_other_projects_name_is_in_the_wire_format() -> None:
    text = SCHEMA.read_text(encoding="utf-8")
    for word in (OTHER, OTHER.capitalize(), "skydive", "Skydive", "opensky", "Opensky"):
        assert word not in text, word


def test_every_example_names_this_product() -> None:
    """Only the fields that name a program are checked, in the examples that carry them.

    A description that happens to contain the word "brain" is prose, not a name.
    """
    named = 0
    for definition in schema()["$defs"].values():
        for example in definition.get("examples", []) or []:
            if not isinstance(example, dict):
                continue
            for key in ("client", "brain"):
                value = example.get(key)
                if isinstance(value, str):
                    named += 1
                    assert value.lower().startswith("drishti"), (key, value)
    assert named, "no example names a client or a brain, so this test checked nothing"


def test_the_negotiated_fields_did_not_change() -> None:
    """What a client and a brain actually compare: the version and the endpoint."""
    got = schema()
    assert got["x-version"] == 1
    assert got["x-endpoint"]["path"] == "/v1/session"


def test_nothing_in_the_product_reads_the_urn() -> None:
    """So an older client that still sends the previous name is not refused: it never
    sent the urn at all, and nothing here looks at it."""
    for path in SOURCE.rglob("*.py"):
        text = path.read_text(encoding="utf-8", errors="ignore")
        assert "urn:drishti:protocol" not in text, path
        assert OTHER_URN not in text, path
