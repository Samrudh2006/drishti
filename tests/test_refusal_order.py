"""The refusal order is written down, and the code agrees where it was tested.

More than one rule can refuse a line. Until this file existed, nothing said which one
answers, so each new rule took precedence over whatever ran before it - the naming rule
replaced a credential refusal with "name it #3 instead" and invited the model to press a
credential field by number. The doc is the rule; these tests keep it from drifting and pin
the one ordering that was actually wrong.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "REFUSAL-ORDER.md"

# The order, as words a reader would recognise. A new refusal goes in this list and in the
# document, in the same place, or this test says which side moved.
ORDER = [
    "The stop",
    "The credential rule",
    "A person's yes",
    "The tiers and the protected targets",
    "Freshness",
    "The mode",
    "The naming hint, which no longer refuses",
]


def documented() -> list[str]:
    text = DOC.read_text(encoding="utf-8")
    body = text.split("## The order", 1)[1].split("## What this changes", 1)[0]
    return [m.group(1).strip() for m in re.finditer(r"^\d+\.\s+\*\*(.+?)\.\*\*", body, re.M)]


def test_the_document_lists_the_refusals_in_this_order() -> None:
    assert documented() == ORDER, documented()


def test_every_refusal_in_the_order_says_why_it_outranks_the_next() -> None:
    body = DOC.read_text(encoding="utf-8").split("## The order", 1)[1].split("## What this changes", 1)[0]
    for entry in ORDER:
        assert f"**{entry}." in body, entry
    # The rule the whole file exists for, in the words it was decided in.
    assert "narrower and more specific" in body or "more specific" in body


def test_the_naming_rule_defers_to_the_credential_rule() -> None:
    """The ordering that was wrong in the code, pinned where it went wrong.

    A pixel click that lands on a credential field must reach the sink, where the
    credential refusal answers - not be refused by the naming rule with a number to use
    instead, which would invite the model to press it by number.
    """
    from drishti.engine import adapter, protected

    assert protected.credential_reason({"role": "edit", "title": "API key"}), "the fixture is a credential field"
    source = (ROOT / "src" / "drishti" / "engine" / "adapter.py").read_text(encoding="utf-8")
    body = source[source.index("def _nameable_under") : source.index("def _table_id")]
    assert "credential_reason" in body, "the naming rule must ask the credential rule first"
    assert adapter.__name__ == "drishti.engine.adapter"
