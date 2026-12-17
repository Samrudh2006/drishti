"""Rewriting the selected text in place, and refusing when the selection moved.

The trigger is ours and local; the rewrite is one model call on the selection only;
and the replacement happens only while the selection is still the text it was. These
tests hold all three, in the four languages, and the case that matters most: the
person selects something else while the model is writing, and nothing is overwritten.
"""

from __future__ import annotations

import pytest

from drishti.engine import transform


def selected(text: str = "hey can u send me the thing asap", app: str = "Notepad") -> transform.Selection:
    return transform.Selection(text=text, app=app, window="Notepad|windows=1")


def run(
    *,
    said: str = "make this formal",
    selection: transform.Selection | None = None,
    rewritten: str = "Could you please send me the document as soon as possible?",
    now: transform.Selection | None | str = "same",
    taken: bool = True,
) -> tuple[transform.Result, list[str]]:
    """One transform, with the selection read again as `now` says."""
    calls: list[str] = []
    first = selection or selected()

    def rewrite(text: str, instruction: str) -> str:
        calls.append(text)
        assert instruction
        return rewritten

    def read_again() -> transform.Selection | None:
        if now == "same":
            return first
        return now  # type: ignore[return-value]

    def replace(text: str) -> bool:
        calls.append("replaced:" + text)
        return taken

    got = transform.match_phrase(said)
    assert got is not None, said
    return (
        transform.apply(first, got, rewrite=rewrite, read_selection=read_again, replace_selection=replace),
        calls,
    )


# ------------------------------------------------------------------ the phrases


@pytest.mark.parametrize(
    ("said", "op"),
    [
        ("make this formal", transform.FORMAL),
        ("make it more formal", transform.FORMAL),
        ("rewrite this formal", transform.FORMAL),
        ("shorten this", transform.SHORTER),
        ("make it shorter", transform.SHORTER),
        ("make this plainer", transform.PLAINER),
        ("fix the grammar", transform.FIXED),
        ("fix this", transform.FIXED),
    ],
)
def test_english_phrases(said: str, op: str) -> None:
    got = transform.match_phrase(said)
    assert got is not None and got.op == op


@pytest.mark.parametrize(
    "said",
    ["idi formal ga cheyandi", "idhi formal ga chey", "deenni short ga cheyandi", "idi grammar fix cheyandi"],
)
def test_tenglish_phrases(said: str) -> None:
    assert transform.match_phrase(said) is not None


@pytest.mark.parametrize(
    "said",
    ["దీన్ని ఫార్మల్ గా చేయండి", "దీన్ని చిన్నగా చేయండి", "దీన్ని సరిచేయండి", "దీన్ని హిందీలోకి అనువదించండి"],
)
def test_telugu_phrases(said: str) -> None:
    assert transform.match_phrase(said) is not None


@pytest.mark.parametrize("said", ["इसे औपचारिक बनाएं", "इसे छोटा करें", "इसे ठीक करें", "इसे तेलुगु में अनुवाद करें"])
def test_hindi_phrases(said: str) -> None:
    assert transform.match_phrase(said) is not None


@pytest.mark.parametrize(
    ("said", "target"),
    [
        ("translate this to hindi", ""),
        ("idi hindi lo cheyandi", "hi"),
        ("దీన్ని తెలుగులోకి అనువదించండి", "te"),
        ("इसे अंग्रेजी में अनुवाद करें", "en"),
    ],
)
def test_a_translation_names_its_language(said: str, target: str) -> None:
    got = transform.match_phrase(said)
    if target == "":
        assert got is None, "an English phrase that names no language we know is not ours"
    else:
        assert got is not None and got.target == target


@pytest.mark.parametrize("said", ["make this formal and then email it", "what does formal mean", "cliquez ici"])
def test_anything_else_is_not_ours(said: str) -> None:
    assert transform.match_phrase(said) is None


# ------------------------------------------------------------------- the work


def test_the_selection_is_replaced_in_place() -> None:
    result, calls = run()
    assert result.ok
    assert calls[0] == "hey can u send me the thing asap", "the model saw the selection and nothing else"
    assert calls[-1].startswith("replaced:Could you please")
    assert "formal" in result.sentence


def test_a_selection_that_moved_is_not_overwritten() -> None:
    """The one outcome nobody asked for: their new selection replaced by a rewrite of
    the old one."""
    result, calls = run(now=selected("something else entirely"))
    assert not result.ok
    assert "selection changed" in result.sentence
    assert not any(call.startswith("replaced:") for call in calls)


def test_a_selection_that_cannot_be_read_again_is_not_overwritten() -> None:
    result, calls = run(now=None)
    assert not result.ok
    assert not any(call.startswith("replaced:") for call in calls)


def test_nothing_selected_says_so_without_a_model_call() -> None:
    calls: list[str] = []
    result = transform.apply(
        selected("   "),
        transform.Transform(transform.FORMAL),
        rewrite=lambda text, instruction: calls.append(text) or "x",
        read_selection=lambda: None,
        replace_selection=lambda text: True,
    )
    assert not result.ok and calls == []


def test_a_rewrite_that_changes_nothing_does_not_touch_the_selection() -> None:
    result, calls = run(rewritten="hey can u send me the thing asap")
    assert result.ok
    assert "nothing was replaced" in result.sentence
    assert not any(call.startswith("replaced:") for call in calls)


def test_a_rewrite_that_fails_leaves_the_selection_alone() -> None:
    def explode(text: str, instruction: str) -> str:
        raise RuntimeError("no key")

    result = transform.apply(
        selected(),
        transform.Transform(transform.FORMAL),
        rewrite=explode,
        read_selection=lambda: selected(),
        replace_selection=lambda text: True,
    )
    assert not result.ok
    assert "left alone" in result.sentence


def test_a_replacement_the_app_refused_is_reported_as_such() -> None:
    result, _ = run(taken=False)
    assert not result.ok
    assert "did not take" in result.sentence


def test_an_empty_rewrite_is_never_pasted_over_a_selection() -> None:
    result, calls = run(rewritten="   ")
    assert not result.ok
    assert not any(call.startswith("replaced:") for call in calls)


def test_the_identity_of_a_selection_covers_its_text_and_where_it_was() -> None:
    here = selected()
    assert here.key() == selected().key()
    assert here.key() != selected("other text").key()
    assert here.key() != transform.Selection(text=here.text, app="Notepad", window="Other|windows=2").key()
