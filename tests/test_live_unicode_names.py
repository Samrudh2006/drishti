"""Spoken target names preserve Indic letters and the signs that distinguish them."""

import pytest

from drishti.engine.live.resolve import match_ax, words


@pytest.mark.parametrize(
    ("name", "neighbor", "tokens"),
    [
        ("సేవ్ చేయండి", "రద్దు చేయండి", ["సేవ్", "చేయండి"]),
        ("फ़ाइल खोलें", "फ़ाइल सहेजें", ["फ़ाइल", "खोलें"]),
        ("Visit చిత్రాలు", "Visit చిరునామా", ["visit", "చిత్రాలు"]),
    ],
)
def test_spoken_name_matches_original_script(name, neighbor, tokens):
    assert words(name) == tokens
    distractor = {"title": neighbor, "role": "AXButton", "y": 10, "w": 50, "h": 24}
    correct = {"title": name, "role": "AXButton", "y": 40, "w": 50, "h": 24}
    assert match_ax(name, [distractor, correct]) == (correct, 1.0)
    # The same names also arrive as the static-text rows from screen OCR.
    correct = {**correct, "role": "AXStaticText"}
    assert match_ax(name, [correct]) == (correct, 0.8)


def test_distinct_combining_marks_are_not_removed():
    assert words("కా कि") == ["కా", "कि"]
    assert match_ax("కా", [{"role": "AXButton", "title": "కీ"}]) is None


def test_normalizes_canonical_equivalents_without_changing_english_token_rules():
    assert words("Cafe\u0301 / Results Class 2") == ["café", "result", "class", "2"]
    row = {"role": "AXButton", "title": "Café"}
    assert match_ax("Cafe\u0301", [row]) == (row, 1.0)
