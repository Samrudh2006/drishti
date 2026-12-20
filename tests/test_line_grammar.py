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

# One sample of each form, as a model held to the grammar would write it.
SAMPLES: dict[str, str] = {
    "press": "press #2",
    "type": 'type #3 "hello"',
    "focus": "focus #4",
    "click": "click 10 20",
    "double": "double 10 20",
    "move": "move 10 20",
    "drag": "drag 10 20 30 40",
    "scroll": "scroll 10 20 0 -3",
    "wait": "wait 500",
    "say": 'say "I cannot see a Save button"',
    "done": 'done "saved it"',
    "note": 'note "the field was empty"',
    "open": "open firefox",
    "run": 'run "make test"',
    "read": 'read "notes.txt"',
    "write": "write notes.txt",
    "clipboard": "clipboard read",
    "sheet": 'sheet append "https://docs.example.com/s" "A2" "one\ttwo"',
    "doc": 'doc append "https://docs.example.com/x" "the text"',
    "copy": "copy 10 20 30 40",
    "task": 'task add "buy milk"',
    "point": "point 10 20",
    "inspect": "inspect 10 20 30 40",
    "hold": "hold 10 20",
    "release": "release 10 20",
}


def test_every_verb_the_engine_knows_has_a_form() -> None:
    """A verb added to the engine's table must appear here, or the build fails."""
    missing = sorted((set(VERBS) | set(INK_VERBS) | {"ink"}) - verbs_covered())
    assert missing == [], f"the decoder has no form for {missing}, so it could never write it"


def test_every_form_is_a_line_the_parser_accepts() -> None:
    """The other direction: a form here that the parser refuses is a dead end."""
    for verb, sample in SAMPLES.items():
        parsed = parse(sample, elements={2, 3, 4})
        assert isinstance(parsed, Decision), f"{verb}: {sample!r} parsed as {parsed!r}"
        assert not isinstance(parsed, Refusal), f"{verb}: {sample!r} was refused"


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
