"""Record draw.py's answers before its rewrite."""

import json
import pathlib
import sys

sys.path.insert(0, "src")

from drishti import draw
from drishti.engine.commands import Rejected, parse_line

LINES = [
    "box 10 20 100 50",
    "box 10 20 100 50 \"Sign here\"",
    "box #3 \"the button\"",
    "highlight 0 0 200 100 keep",
    "circle 50 60 20",
    "circle #2 \"target\" color=red",
    "ellipse 10 10 40 20 id=spot",
    "line 0 0 100 100 width=4",
    "arrow 10 10 90 90 \"next\" straight",
    "stroke 0 0 10 10 20 30 40 50",
    "step 1 100 100 \"first\"",
    "step 1 #4 \"first\"",
    "label 5 5 \"tag\" icon=star.fill",
    "card 200 200 \"line one\\nline two\" keep",
    "text 30 30 \"plain text\"",
    "pen 0 0 5 5 5 0 -5 5",
    "marker 10 10 20 0 speed=fast",
    "erase @spot",
    "erase 0 0 10 10",
    "clear",
    "answer \"# Title\\n- one\\n- two\"",
    "answer #2 \"yes\"",
    "answer 10 10 \"yes\" color=#11223344",
    "box 10 20",
    "circle 10 20",
    "box a b c d",
    "box 10 20 100 50 color=notacolour",
    "line 0 0 0 0",
    "box 900 900 400 400",
    "step 0 10 10",
    "step 100 10 10",
    "stroke 0 0",
    "pen 0 0",
    "label 5 5",
    "Label the field",
    "Step 1: open the menu",
    "draw a box around the button",
    "box 10 20 100 50 \"a, b\"",
    "label 5 5 \"say \\\"hi\\\"\"",
    "text 1 1 \"caf\u00e9 \u4f60\u597d\"",
    "box -5 -5 10 10",
    "circle 1000 1000 5",
    "answer \"[link](https://example.com)\"",
    "",
    "   ",
]

W, H = 800, 600


def outcome(value):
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
    out["frame"] = outcome_frame(value)
    return out


def outcome_frame(value):
    scaled = draw.to_frame(value, W, H)
    if isinstance(scaled, Rejected):
        return {"kind": "Rejected", "reason": scaled.reason}
    return {"kind": type(scaled).__name__, "formatted": draw.format_line(scaled)}


cases = []
for line in LINES:
    parsed = parse_line(line, width=W, height=H)
    cases.append({"line": line, "parsed": outcome(parsed)})

extras = {
    "tokens": [],
    "unquote": [],
    "strip_links": [],
    "asks_for_secret": [],
}
for text in ['a b c', 'a "b c" d', "a 'b c' d", 'a "unclosed', 'a, b, c', '', '  x  ', 'a "b, c" d']:
    got = draw.tokens(text)
    extras["tokens"].append({"text": text, "tokens": got if isinstance(got, list) else {"bad": got.reason}})
for text in ['"hi"', "'hi'", 'hi', '"a\\"b"', '""', '"unclosed']:
    try:
        extras["unquote"].append({"text": text, "value": draw.unquote(text)})
    except Exception as exc:  # noqa: BLE001 - the recorded answer is the point
        extras["unquote"].append({"text": text, "error": f"{type(exc).__name__}: {exc}"})
for text in [
    "see [docs](https://example.com/x) now",
    "<https://example.com>",
    "no link here",
    "[a](b) and [c](d)",
    "![img](https://example.com/i.png)",
]:
    extras["strip_links"].append({"text": text, "value": draw.strip_links(text)})
for text in ["enter your password", "type the api key", "click save", "what is your pin?", ""]:
    extras["asks_for_secret"].append({"text": text, "value": draw.asks_for_secret(text)})

# The budget, as a sequence: three answers in one turn, kept drawings, a flood.
budget = draw.DrawBudget()
budget.new_turn()
budget_steps = []
for line, now in [
    ('answer "one"', 0.0),
    ('answer "two"', 0.1),
    ('answer "three"', 0.2),
    ("box 1 1 2 2 id=a keep", 0.3),
    ("box 1 1 2 2 id=b keep", 0.4),
    ("clear", 0.5),
    ("box 1 1 2 2", 0.6),
]:
    parsed = parse_line(line, width=W, height=H)
    budget_steps.append({"line": line, "refusal": budget.check(parsed, now)})
for i in range(30):
    parsed = parse_line("box 1 1 2 2", width=W, height=H)
    budget_steps.append({"line": f"flood {i}", "refusal": budget.check(parsed, 1.0 + i * 0.01)})
extras["budget"] = budget_steps

pathlib.Path("tests/corpus/draw_corpus.json").write_text(
    json.dumps({"width": W, "height": H, "cases": cases, "extras": extras}, indent=0, default=str)
)
print("cases:", len(cases), "refusals:", sum(1 for s in budget_steps if s["refusal"]))
