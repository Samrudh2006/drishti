"""Draw lines: the whole grammar, replayed against what it answered before.

`src/drishti/draw.py` is 93.6 percent upstream text and its grammar is the product's
visible behaviour, so the corpus comes first: tests/corpus/draw_corpus.json was recorded
from the module as it stood by scripts/record_draw_corpus.py, and this replays it.

It holds 45 lines through the command parser the model's lines go through - every shape
and ink verb with and without options, element refs (#3), quoted text with commas and
escapes, unicode, an id, a colour, keep, an icon, a width, a speed, straight, erase by id
and by box, clear, three forms of answer, and the refusals: missing geometry, letters
where numbers go, a colour that is not one, a line that collapses to a point, a box off
the screenshot, a step outside 1-99, ink with no moves, and prose that must not become a
command - plus format_line for each parsed line, to_frame on the 0-1000 grid, base_verb,
is_legacy, text_of, the token splitter, the unquoter, the markdown link stripper, the
secret-question test, and a DrawBudget run through answers, kept drawings, a clear and a
flood.
"""

from __future__ import annotations

import json
from pathlib import Path

from drishti import draw
from drishti.engine.commands import Rejected, parse_line

CORPUS = Path(__file__).with_name("corpus") / "draw_corpus.json"


def load() -> dict:
    return json.loads(CORPUS.read_text(encoding="utf-8"))


def plain(value: object) -> object:
    return json.loads(json.dumps(value, default=str))


def frame_of(command, width: int, height: int) -> dict:
    scaled = draw.to_frame(command, width, height)
    if isinstance(scaled, Rejected):
        return {"kind": "Rejected", "reason": scaled.reason}
    return {"kind": type(scaled).__name__, "formatted": draw.format_line(scaled)}


def outcome(value, width: int, height: int) -> dict:
    if value is None:
        return {"kind": "none"}
    kind = type(value).__name__
    out = {"kind": kind, "raw": getattr(value, "raw", None)}
    if kind == "Rejected":
        out["reason"] = value.reason
        return out
    out["verb"] = value.verb
    out["args"] = value.args
    out["formatted"] = draw.format_line(value)
    out["base_verb"] = draw.base_verb(value.verb)
    out["legacy"] = draw.is_legacy(value)
    out["text"] = draw.text_of(value)
    out["frame"] = frame_of(value, width, height)
    return out


def test_the_corpus_is_the_size_it_says_it_is() -> None:
    data = load()
    assert len(data["cases"]) == 45
    assert (data["width"], data["height"]) == (800, 600)


def test_every_line_comes_back_the_same() -> None:
    data = load()
    width, height = data["width"], data["height"]
    wrong = []
    for case in data["cases"]:
        got = plain(outcome(parse_line(case["line"], width=width, height=height), width, height))
        if got != case["parsed"]:
            wrong.append((case["line"], case["parsed"], got))
    assert not wrong, wrong[0]


def test_the_token_splitter_and_the_unquoter_agree() -> None:
    extras = load()["extras"]
    for case in extras["tokens"]:
        got = draw.tokens(case["text"])
        got = got if isinstance(got, list) else {"bad": got.reason}
        assert got == case["tokens"], case["text"]
    for case in extras["unquote"]:
        try:
            got = {"text": case["text"], "value": draw.unquote(case["text"])}
        except Exception as exc:  # noqa: BLE001 - the recorded answer is the point
            got = {"text": case["text"], "error": f"{type(exc).__name__}: {exc}"}
        assert got == case, case["text"]


def test_links_and_secret_questions_agree() -> None:
    extras = load()["extras"]
    for case in extras["strip_links"]:
        assert {"text": case["text"], "value": draw.strip_links(case["text"])} == case
    for case in extras["asks_for_secret"]:
        assert {"text": case["text"], "value": draw.asks_for_secret(case["text"])} == case


def test_the_budget_refuses_the_same_lines() -> None:
    width, height = 800, 600
    budget = draw.DrawBudget()
    budget.new_turn()
    steps = []
    for line, now in [
        ('answer "one"', 0.0),
        ('answer "two"', 0.1),
        ('answer "three"', 0.2),
        ("box 1 1 2 2 id=a keep", 0.3),
        ("box 1 1 2 2 id=b keep", 0.4),
        ("clear", 0.5),
        ("box 1 1 2 2", 0.6),
    ]:
        steps.append({"line": line, "refusal": budget.check(parse_line(line, width=width, height=height), now)})
    for i in range(30):
        steps.append(
            {
                "line": f"flood {i}",
                "refusal": budget.check(parse_line("box 1 1 2 2", width=width, height=height), 1.0 + i * 0.01),
            }
        )
    assert steps == load()["extras"]["budget"]
