"""The decoder's grammar is the engine's own, and a constrained model can still refuse.

A small local model asked for a line invents syntax: on the benchmark window six of ten
attempts wrote lines the parser refuses (`click 2 375 right`, `move #2 375`, `press #2
right`), and each of those turns was spent on a line that could not run. A constrained
decoder makes them impossible. What must not happen is a second grammar that drifts from
the first, so these tests hold the two together: every verb the engine knows has a form
here, every form is a line the parser accepts, and a refusal is in the grammar.
"""

from __future__ import annotations

import pytest

from drishti.engine.commands import INK_VERBS, VERBS
from drishti.engine.decide import Decision, Refusal, parse
from drishti.engine.linegrammar import ENGINE_ONLY, GBNF, GBNF_ELEMENTS, forms, verbs_covered
from drishti.engine.provider.llamacpp import LlamaCppProvider

# At least one sample of every alternative in every form, as a model held to the grammar
# would write it. A list rather than one line per verb because the forms have more than one
# alternative each - `press #N` and `press enter` are two lines the grammar allows - and a
# sample table with one line per verb cannot tell a dropped alternative from a kept one.
SAMPLES: dict[str, list[str]] = {
    "press": ["press #2", "press enter"],
    "type": ['type #3 "hello"', 'type "hello"'],
    "focus": ["focus #4"],
    "click": ["click 10 20", "click 10 20 right"],
    "double": ["double 10 20", "double 10 20 right"],
    "move": ["move 10 20"],
    "drag": ["drag 10 20 30 40"],
    "scroll": ["scroll 10 20 0 -3"],
    "wait": ["wait 500"],
    "say": ['say "I cannot see a Save button"'],
    "done": ["done", 'done "saved it"'],
    "note": ['note "the field was empty"'],
    "open": ["open firefox"],
    "run": ['run "make test"'],
    "read": ['read "notes.txt"'],
    "clipboard": ["clipboard read", 'clipboard write "x"'],
    "sheet": ['sheet append "https://docs.example.com/s" "A2" "one\\ttwo"'],
    "doc": ['doc append "https://docs.example.com/x" "the text"'],
    "copy": ["copy 10 20 30 40"],
    "task": ['task add "buy milk"', "task activate 2", "task done 2"],
    "point": ["point 10 20"],
    "inspect": ["inspect 10 20 30 40"],
    "hold": ["hold 10 20"],
    "release": ["release 10 20"],
}


def test_every_verb_the_engine_knows_has_a_form() -> None:
    """A verb added to the engine's table must appear here, or the build fails."""
    missing = sorted((set(VERBS) | set(INK_VERBS) | {"ink"}) - verbs_covered() - set(ENGINE_ONLY))
    assert missing == [], f"the decoder has no form for {missing}, so it could never write it"
    # A verb taken out of the model's vocabulary needs a reason beside it, and this is
    # the list of them: `write` is the only one, and it is out because the product has
    # no file write in the form the grammar could generate.
    assert set(ENGINE_ONLY) == {"write"}, ENGINE_ONLY


def test_the_grammar_does_not_offer_write() -> None:
    """`write notes.txt` reached the client as the filename typed into a focused field.

    The grammar advertised a verb whose meaning differs on the two sides of the
    engine-to-client mapping, so a constrained model could write a line that silently
    typed a path into whatever had focus. The verb is not offered, and the parser
    refuses the bare form instead of reading it as `type`.
    """
    assert "write" not in forms(), "the grammar still offers a verb the product cannot do"
    assert '"write "' not in GBNF, "the generated grammar still carries a write alternative"
    bare = parse("write notes.txt")
    assert isinstance(bare, Refusal), f"a bare write was read as a line that runs: {bare!r}"
    assert "both in quotes" in bare.reason, bare.reason
    quoted = parse('write "notes.txt" "hello"')
    assert isinstance(quoted, Decision) and quoted.verb == "write", quoted


def test_every_form_is_a_line_the_parser_accepts() -> None:
    """The other direction: a form here that the parser refuses is a dead end."""
    for verb, samples in SAMPLES.items():
        for sample in samples:
            parsed = parse(sample, elements={2, 3, 4})
            assert isinstance(parsed, Decision), f"{verb}: {sample!r} parsed as {parsed!r}"
            assert not isinstance(parsed, Refusal), f"{verb}: {sample!r} was refused"
            # And the parser reads it as the verb the form belongs to: a sample that parses
            # as something else proves a line parses, not that this form does.
            assert parsed.verb == verb, f"{sample!r} parses as {parsed.verb!r}, not {verb!r}"


def test_every_alternative_in_a_form_has_a_sample() -> None:
    """A dropped alternative is invisible to a sample table that only has one line per verb.

    Narrowing `click " " n " " n` to drop its button alternative left every test green
    until this existed: the samples still parsed, and nothing counted what the form offers.
    """
    short = []
    for verb, form in forms().items():
        alternatives = form.count(" | ") + 1
        samples = len(SAMPLES.get(verb, []))
        if samples < alternatives:
            short.append(f"{verb}: {alternatives} alternative(s), {samples} sample(s)")
    assert short == [], "a form offers more lines than the samples prove: " + "; ".join(short)


def test_the_refusal_is_in_the_grammar() -> None:
    """A constrained model must be able to say it cannot, not be forced to invent."""
    assert "say-line" in GBNF
    said = parse('say "I cannot see a Save button"', elements=set())
    assert isinstance(said, Decision) and said.verb == "say"


def test_the_press_form_is_the_one_the_client_runs() -> None:
    """`click #N` is refused by the client's parser, and the grammar must not offer it."""
    from drishti.client import lines as client_lines

    assert "click #" not in GBNF, "the decoder offers a line the client refuses"
    assert client_lines.parse("press #2") is not None
    with pytest.raises(client_lines.BadLine):
        client_lines.parse("click #2")


def test_the_llamacpp_request_carries_the_grammar() -> None:
    """The wiring: a local GGUF server is asked to decode under this grammar."""
    provider = LlamaCppProvider("local", "http://127.0.0.1:8099/v1")
    body = provider.payload([], (), 100)
    assert body["grammar"] == GBNF


def test_a_hosted_provider_is_not_constrained() -> None:
    """The grammar is for a small model on this machine; a hosted model writes its own."""
    from drishti.engine.provider.openai_compatible import OpenAICompatibleProvider

    provider = OpenAICompatibleProvider("gpt", "key", "https://api.example.com/v1")
    assert "grammar" not in provider.payload([], (), 100)


def test_the_forms_table_has_no_duplicate_rule_names() -> None:
    names = [f"{verb}-line" for verb in forms()]
    assert len(names) == len(set(names))


def test_a_table_that_can_answer_for_a_press_does_not_offer_coordinates() -> None:
    """When a named clickable control is in the table, the decoder drops the pixel press.

    Measured on the benchmark window: 18 of 21 failures wrote `click 2 375` - the model
    reading `#2 button "Save" @375,367` and putting the element number in the x slot -
    while `press #2` was offered, taught and verified. The decoder is ours, so it stops
    offering the line the model cannot write correctly.
    """
    from drishti.engine.linegrammar import COORDINATE_PRESSES

    full, elements = forms(), forms(element_only=True)
    for verb in COORDINATE_PRESSES:
        assert verb in full, f"the full grammar lost {verb}"
        assert verb not in elements, f"the element-only grammar still offers {verb}"
    # Everything else stays, including the refusal: a model that cannot find the control
    # in the table must still be able to say so in words.
    assert set(full) - set(elements) == set(COORDINATE_PRESSES)
    assert "say" in elements and "done" in elements and "press" in elements
    assert "click-line" not in GBNF_ELEMENTS and "click-line" in GBNF
    # And what it does offer still parses, in both grammars.
    for sample in ("press #2", 'say "I cannot see Save"', "done"):
        parsed = parse(sample, elements={2, 3, 4})
        assert isinstance(parsed, Decision), f"{sample!r} parsed as {parsed!r}"


def test_every_provider_carries_the_flag_the_engine_sets() -> None:
    """The engine assigns `elements_only` through the protocol, so it must exist there.

    It was declared on the llama.cpp provider only, so the assignment in `_planner_call`
    was guarded by `hasattr` and silently did nothing: the element-only grammar was
    built, tested, and never sent. Declared on the base class, the guard goes away and
    the flag is real for every provider that reads it.
    """
    from drishti.engine.provider.openai_compatible import OpenAICompatibleProvider

    assert OpenAICompatibleProvider.elements_only is False
