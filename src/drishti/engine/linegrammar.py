"""The lines a planner may write, as a grammar a local decoder can be held to.

A small model asked for a line invents syntax: measured on the benchmark window, a 0.6B
and a 1.5B wrote `click 2 375 right`, `click 2 375 [right]`, `move #2 375` and `press #2
right`, and every one of those was refused by the parser, so the task spent its turns
writing lines that could not run. A constrained decoder makes those lines impossible
instead of unlikely: the model still chooses what to say, and the grammar decides what
shape it can say it in.

Two rules this module keeps, because the alternative is a second grammar that drifts:

* THE VERBS COME FROM THE ENGINE'S OWN TABLE (`commands.VERBS`, `INK_VERBS`). A verb
  added there appears here or the test fails, so the decoder cannot fall behind the
  parser it is standing in front of.
* A CONSTRAINED MODEL CAN STILL REFUSE. `say "..."` is in the grammar, and `say` is a
  line the engine shows without acting. A grammar with no refusal in it turns "I cannot
  see Save" into an invented press.

The grammar is GBNF, which is what llama.cpp's server takes in the request body.
"""

from __future__ import annotations

from .commands import INK_VERBS

__all__ = ["COORDINATE_PRESSES", "GBNF", "GBNF_ELEMENTS", "forms", "verbs_covered"]

# The press forms that name a point instead of a control. Dropped from the grammar
# when the turn's table can answer for a press: a coordinate press is the line a small
# model keeps writing wrong (18 of 21 failures on the benchmark window wrote
# `click 2 375`, reading `#2 button "Save" @375,367` and putting the element number in
# the x slot), and when a named clickable control is in the table, pressing it by name
# is strictly better - checked against the control's own state, aimed at its own box,
# and it survives a window that moves.
COORDINATE_PRESSES = ("click", "double")


def _quoted() -> str:
    return '"\\"" ([^"\\n] | "\\n")* "\\""'


def forms(*, element_only: bool = False) -> dict[str, str]:
    """One alternative per verb, keyed by the verb, as the body of a GBNF rule.

    Every alternative here is a line `engine.decide.parse` reads as that verb; the test
    walks this table and parses one sample of each, so a form that the parser does not
    accept cannot sit here quietly.

    `element_only`: drop the press forms that name a point. What is left is every line
    that can press a control by name, plus `say "..."`, so a model that cannot find the
    control in the table can still refuse in words.
    """
    n = "n"
    q = "quoted"
    table = {
        # A control by number: the line the client resolves in the table the model was
        # shown. `press #N` is the only press form the client's parser takes; `click #N`
        # is refused by name, and the engine used to advise exactly that.
        "press": f'"press #" {n} | "press " key',
        "type": f'"type #" {n} " " {q} | "type " {q}',
        "focus": f'"focus #" {n}',
        "click": f'"click " {n} " " {n} | "click " {n} " " {n} " " button',
        "double": f'"double " {n} " " {n} | "double " {n} " " {n} " " button',
        "move": f'"move " {n} " " {n}',
        "drag": f'"drag " {n} " " {n} " " {n} " " {n}',
        "scroll": f'"scroll " {n} " " {n} " " {n} " " {n}',
        "wait": f'"wait " {n}',
        # The refusal, and the two lines that end a task. `say` is shown and not acted on,
        # which is what makes it a refusal the model can reach for.
        "say": f'"say " {q}',
        "done": f'"done" | "done " {q}',
        "note": f'"note " {q}',
        # The rest take free text after the verb. They are rarer than the five above and
        # their arguments are not numbers, so the grammar holds their first word and lets
        # the rest through: a constrained `open firefox` is still a line the parser reads.
        "open": '"open " text',
        # The arguments the parser insists on: a command and a path in quotes, a
        # clipboard side, a row of tab-separated cells, an http address.
        "run": f'"run " {q}',
        "read": f'"read " {q}',
        # `write` is not offered. The client has a file write, but only as a path and
        # the text both in quotes; the bare form the grammar could generate
        # (`write notes.txt`) is the engine's synonym for `type`, and it reached the
        # client as text typed into whatever field had focus. A model told it may
        # `write` something means a capability the product does not have in the form
        # it can write, so the grammar does not teach it.
        "clipboard": f'"clipboard read" | "clipboard write " {q}',
        # A row into a spreadsheet, and a document: an address, then the text.
        "sheet": f'"sheet append " {q} " " {q} " " {q}',
        "doc": f'"doc append " url " " {q}',
        "copy": f'"copy " {n} " " {n} " " {n} " " {n}',
        "task": f'"task add " text | "task activate " {n} | "task done " {n}',
        "point": f'"point " {n} " " {n}',
        "inspect": f'"inspect " {n} " " {n} " " {n} " " {n}',
        "hold": f'"hold " {n} " " {n}',
        "release": f'"release " {n} " " {n}',
    }
    if element_only:
        for verb in COORDINATE_PRESSES:
            table.pop(verb, None)
    return table


# Verbs the engine knows and the model is not offered, each with the reason. This is
# not a hole in the coverage test: the test asserts this set is exactly these words, so
# a verb cannot vanish from the model's vocabulary without a reason written here.
ENGINE_ONLY: dict[str, str] = {
    "write": (
        "the client has a file write, but only as a path and the text both in quotes, and "
        "the bare form the grammar could generate (`write notes.txt`) is the engine's own "
        "synonym for `type`. A model told it may `write` something means a capability the "
        "product does not have in a form it can write, so the grammar does not teach it."
    ),
}


def verbs_covered() -> set[str]:
    """The verbs this grammar has a form for, `ink` included, minus the engine's own."""
    return (set(forms()) | set(INK_VERBS) | {"ink"}) - set(ENGINE_ONLY)


def _ink_rules() -> str:
    """`ink <shape> ...`: the overlay verbs, one rule each, from the engine's own set."""
    shapes = sorted(INK_VERBS)
    return "ink ::= " + " | ".join(f'"ink {shape} " text' for shape in shapes)


def _build(table: dict[str, str]) -> str:
    alternatives = " | ".join(f"{verb}-line" for verb in sorted(table))
    lines = [
        "# One line per turn. Generated from engine/commands.py by engine/linegrammar.py.",
        "root ::= line",
        f"line ::= {alternatives} | ink",
        "n ::= [0-9]+",
        "button ::= \"left\" | \"right\" | \"middle\"",
        "key ::= [a-z0-9+]+",
        f"quoted ::= {_quoted()}",
        "text ::= quoted | [^\\n]+",
        "url ::= \"\\\"http\" [^\\n\"]* \"\\\"\"",
        _ink_rules(),
    ]
    for verb in sorted(table):
        lines.append(f"{verb}-line ::= {table[verb]}")
    return "\n".join(lines) + "\n"


GBNF = _build(forms())
# The same grammar with the coordinate presses removed, for a turn whose table can
# answer for a press.
GBNF_ELEMENTS = _build(forms(element_only=True))
