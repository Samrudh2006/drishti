"""The upstream notice in NOTICE is still the upstream notice.

NOTICE reproduces the upstream MIT licence because that licence requires it to travel with
the code. A notice that is correct today and unedited tomorrow is a legal problem that no
other test would catch: every other test asks what our tree says, and none of them asks
whether what it says is still theirs.

The check is against the pinned commit rather than against a copy, so an upstream change
of licence is noticed here. It needs the network, so it is marked `network` and skips
rather than fails without one - a gate that goes red for want of a network is a gate that
gets muted.
"""

from __future__ import annotations

import re
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = "https://raw.githubusercontent.com/walidboulanouar/freefall/{commit}/LICENSE"
# The heading NOTICE replaces with its own header, and the only line allowed to differ.
DROPPED = "MIT License"


def pinned() -> str:
    return (ROOT / "docs" / "PINNED.txt").read_text(encoding="utf-8").split()[0].strip()


def upstream_notice() -> str:
    url = UPSTREAM.format(commit=pinned())
    try:
        with urllib.request.urlopen(url, timeout=20) as response:  # noqa: S310 - a fixed https URL
            return str(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        pytest.skip(f"no network to check the upstream notice: {exc}")


def notice_body() -> str:
    text = (ROOT / "NOTICE").read_text(encoding="utf-8")
    start = text.index("Copyright (c)")
    return text[start:].strip()


def normalise(text: str) -> list[str]:
    lines = [line.rstrip() for line in text.strip().splitlines()]
    return [line for line in lines if line.strip() and line.strip() != DROPPED]


@pytest.mark.network
def test_notice_carries_the_upstream_licence_verbatim() -> None:
    theirs = normalise(upstream_notice())
    ours = normalise(notice_body())
    if theirs != ours:
        import difflib

        diff = "\n".join(difflib.unified_diff(theirs, ours, "upstream LICENSE", "NOTICE", lineterm=""))
        pytest.fail(
            "NOTICE no longer reproduces the upstream MIT notice at "
            f"{pinned()}. The upstream notice must travel with the code it covers:\n{diff}"
        )


@pytest.mark.network
def test_notice_names_the_pinned_commit_it_was_checked_against() -> None:
    text = (ROOT / "NOTICE").read_text(encoding="utf-8")
    assert re.search(r"027b9aa|docs/ATTRIBUTION", text), "NOTICE points at the attribution record"
    attribution = (ROOT / "docs" / "ATTRIBUTION.md").read_text(encoding="utf-8")
    assert pinned() in attribution, "ATTRIBUTION names the pinned commit"
