"""What the live package does, outside its providers.

The first slice of the preparation for porting `src/vendored/live/`: the words and
the scoring the accessibility matcher uses to turn "the second result" into an
element, the ordinal and role vocabularies, the audio resampler, the usage
arithmetic, and how a live spec picks a backend.

What is not pinned here: the provider modules (gemini, openai, qwen), which speak
to a network, and `agent.py`, which runs the session. Both need a live connection
or a scripted stream to say anything useful, and the fake backend is what those
tests use.

`RESOLVE`, `BASE` and `LIVE` are the lines the port changes.
"""

from __future__ import annotations

import importlib
from typing import Any

import pytest

RESOLVE = "drishti.engine.live.resolve"
BASE = "drishti.engine.live.base"
LIVE = "drishti.engine.live"

resolve = importlib.import_module(RESOLVE)
base = importlib.import_module(BASE)
live = importlib.import_module(LIVE)


# -- words and candidates ---------------------------------------------------


def test_words_lower_and_singularise() -> None:
    assert resolve.words("Click the Results") == ["click", "the", "result"]
    assert resolve.words("Address Bar 2") == ["address", "bar", "2"]
    assert resolve.words("Class") == ["class"]  # a double s is not a plural
    assert resolve.words("") == []


def test_a_candidate_is_read_from_its_own_fields() -> None:
    candidate = {"title": "Save", "label": "", "placeholder": "file name", "id": "btn1", "value": ""}
    assert resolve.candidate_text(candidate) == "Save  file name btn1 "
    assert resolve.describe({"role": "AXButton", **candidate}) == "AXButton 'Save'"


def test_describe_falls_back_through_the_fields() -> None:
    assert resolve.describe({"role": "AXButton", "label": "OK"}) == "AXButton 'OK'"
    assert resolve.describe({"role": "AXButton", "placeholder": "type here"}) == "AXButton 'type here'"
    assert resolve.describe({"role": "AXButton"}) == "AXButton ''"


# -- scoring ----------------------------------------------------------------


def test_a_full_word_match_scores_high() -> None:
    candidate = {"role": "AXButton", "title": "Save"}
    assert resolve.score_candidate(["save"], None, candidate) == pytest.approx(1.0)


def test_a_partial_match_scores_in_proportion() -> None:
    candidate = {"role": "AXButton", "title": "Save"}
    assert resolve.score_candidate(["save", "as"], None, candidate) == pytest.approx(0.5)


def test_a_word_has_to_be_the_same_word() -> None:
    """A different inflection does not score: "save" does not find "Saving"."""
    candidate = {"role": "AXButton", "title": "Saving"}
    assert resolve.score_candidate(["save"], None, candidate) == 0.0
    assert resolve.score_candidate(["saving"], None, candidate) == pytest.approx(1.0)


def test_a_wanted_role_is_rewarded_and_a_missing_one_halves_the_score() -> None:
    button = {"role": "AXButton", "title": "Save"}
    assert resolve.score_candidate(["save"], {"AXButton"}, button) == pytest.approx(1.0)
    assert resolve.score_candidate(["save"], {"AXTextField"}, button) == pytest.approx(0.5)


def test_static_text_and_non_interactive_roles_are_discounted() -> None:
    assert resolve.score_candidate(["save"], None, {"role": "AXStaticText", "title": "Save"}) == pytest.approx(0.8)
    assert resolve.score_candidate(["save"], None, {"role": "AXGroup", "title": "Save"}) == pytest.approx(0.6)


def test_a_candidate_with_no_size_scores_zero() -> None:
    assert resolve.score_candidate(["save"], None, {"role": "AXButton", "title": "Save", "w": 0, "h": 10}) == 0.0


def test_a_wordless_target_leans_on_the_role() -> None:
    assert resolve.score_candidate([], {"AXButton"}, {"role": "AXButton", "title": "x"}) > 0
    assert resolve.score_candidate([], None, {"role": "AXButton", "title": "x"}) == 0.0


# -- the matcher ------------------------------------------------------------


def rows() -> list[dict[str, Any]]:
    return [
        {"role": "AXStaticText", "title": "Results", "x": 0, "y": 0, "w": 100, "h": 20},
        {"role": "AXLink", "title": "First result", "x": 0, "y": 100, "w": 200, "h": 20},
        {"role": "AXLink", "title": "Second result", "x": 0, "y": 140, "w": 200, "h": 20},
        {"role": "AXLink", "title": "Third result", "x": 0, "y": 180, "w": 200, "h": 20},
    ]


def test_the_best_candidate_wins() -> None:
    found = resolve.match_ax("save", [{"role": "AXButton", "title": "Save", "w": 10, "h": 10}])
    assert found is not None
    candidate, score = found
    assert candidate["title"] == "Save" and score == pytest.approx(1.0)


def test_nothing_good_enough_is_no_match() -> None:
    assert resolve.match_ax("save", [{"role": "AXButton", "title": "Cancel", "w": 10, "h": 10}]) is None
    assert resolve.match_ax("save", []) is None


def test_a_second_result_is_the_second_row_in_reading_order() -> None:
    found = resolve.match_ax("the second result", rows())
    assert found is not None
    assert found[0]["title"] == "Second result"


def test_the_last_result_is_the_last_row() -> None:
    found = resolve.match_ax("the last result", rows())
    assert found is not None
    assert found[0]["title"] == "Third result"


def test_an_ordinal_past_the_end_matches_nothing() -> None:
    assert resolve.match_ax("the fifth result", rows()) is None


def test_a_role_word_narrows_the_search() -> None:
    found = resolve.match_ax("link first", rows())
    assert found is not None
    assert found[0]["title"] == "First result"


# -- audio and usage --------------------------------------------------------


def test_resampling_to_the_same_rate_returns_the_bytes() -> None:
    pcm = b"\x01\x00" * 100
    assert base.resample_pcm16(pcm, 16000, 16000) is pcm


def test_an_empty_buffer_stays_empty() -> None:
    assert base.resample_pcm16(b"", 48000, 16000) == b""


def test_resampling_halves_the_rate_and_roughly_the_length() -> None:
    pcm = b"\x00\x00" * 480
    out = base.resample_pcm16(pcm, 48000, 24000)
    assert len(out) == 2 * 240


def test_usage_adds_up_and_prices_by_model() -> None:
    total = base.Usage()
    total.add(base.Usage(in_audio=1_000_000))
    total.add(base.Usage(out_audio=1_000_000))
    assert (total.in_audio, total.out_audio, total.total()) == (1_000_000, 1_000_000, 2_000_000)
    assert total.cost("no such model") == 0.0


# -- which backend a spec asks for -----------------------------------------


def test_every_live_vendor_maps_to_a_module() -> None:
    assert set(live.LIVE_VENDORS.values()) == {"gemini", "openai", "qwen", "fake"}


def test_an_unknown_live_vendor_is_refused_and_lists_the_known_ones() -> None:
    with pytest.raises(ValueError) as raised:
        live.make_backend("nonsense:model", config=None)
    assert "unknown live provider 'nonsense'" in str(raised.value)
    assert "gemini-live" in str(raised.value)


def test_the_fake_backend_is_the_one_a_scripted_spec_builds() -> None:
    backend = live.make_backend("fake:demo", config=None, silence_ms=10)
    assert backend.name.startswith("fake")
    assert backend.model == "demo"
