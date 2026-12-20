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
from drishti.engine.linegrammar import GBNF, forms, verbs_covered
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
    "write": ["write notes.txt"],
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
    missing = sorted((set(VERBS) | set(INK_VERBS) | {"ink"}) - verbs_covered())
    assert missing == [], f"the decoder has no form for {missing}, so it could never write it"


def test_every_form_is_a_line_the_parser_accepts() -> None:
    """The other direction: a form here that the parser refuses is a dead end."""
    for verb, samples in SAMPLES.items():
        for sample in samples:
            parsed = parse(sample, elements={2, 3, 4})
            assert isinstance(parsed, Decision), f"{verb}: {sample!r} parsed as {parsed!r}"
            assert not isinstance(parsed, Refusal), f"{verb}: {sample!r} was refused"
            # And the parser reads it as the verb the form belongs to: a sample that parses
            # as something else proves a line parses, not that this form does.
            expected = KNOWN_VERB_MISMATCH.get(verb, verb)
            assert parsed.verb == expected, f"{sample!r} parses as {parsed.verb!r}, not {expected!r}"


# Verbs whose form the parser reads as a different verb. Not an exemption for convenience:
# each one is a defect with a test of its own below, so the day it is fixed that test fails
# and points at the line to delete here.
KNOWN_VERB_MISMATCH = {"write": "type"}


def test_write_is_offered_by_the_grammar_and_the_parser_reads_it_as_typing() -> None:
    """A model told it may write `write notes.txt` types that string into the focused field.

    `commands.py` maps the engine's `write` to the client's `type` line, which is right -
    the client has no file-write line - but `engine.decide.parse` applies the same mapping
    to the model's own line, so the intent is gone before the engine can act on it. The
    grammar offers `write` as a verb of its own, so a constrained model can be told to
    write a file and have the product type its name instead. This test pins the behaviour
    so the fix has to delete it.
    """
    parsed = parse("write notes.txt")
    assert isinstance(parsed, Decision)
    assert parsed.verb == "type", parsed
    assert parsed.fields.get("text") == "notes.txt", parsed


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
