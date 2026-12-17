"""The address rules, replayed against what they answered before they were rewritten.

`open_links.py` decides two things and both are load-bearing: whether a name said after
"open" is an address to open as a link, and whether an address is one this product will
hand to the operating system. Getting the first wrong opens a search for a folder that
does not exist; getting the second wrong hands the OS a scheme it should refuse, which is
how `javascript:` and `file:` get in.

`tests/corpus/open_links_corpus.json` holds 60 names and addresses with the answers the
module gave when the corpus was recorded - domains with and without a path, ports, bundle
identifiers, file suffixes, a bare word, an empty string, every scheme that must be
refused, mailto with and without fields, spaces, bad percent escapes, unicode and the
near-miss hosts that only look like domains. This file replays them.
"""

from __future__ import annotations

import json
from pathlib import Path

from drishti import open_links

CORPUS = Path(__file__).with_name("corpus") / "open_links_corpus.json"


def load() -> list[dict]:
    return json.loads(CORPUS.read_text(encoding="utf-8"))["cases"]


def test_the_corpus_is_the_size_it_says_it_is() -> None:
    assert len(load()) == 60


def test_a_name_is_read_as_a_link_the_way_it_was() -> None:
    wrong = [(c["name"], c["link"], open_links.instant_link(c["name"])) for c in load() if open_links.instant_link(c["name"]) != c["link"]]
    assert not wrong, f"{len(wrong)} names read differently, first: {wrong[0]}"


def test_an_address_is_refused_the_way_it_was() -> None:
    wrong = [(c["name"], c["error"], open_links.link_error(c["name"])) for c in load() if open_links.link_error(c["name"]) != c["error"]]
    assert not wrong, f"{len(wrong)} addresses refused differently, first: {wrong[0]}"
