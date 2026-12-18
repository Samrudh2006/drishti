"""Record the command grammar's reading of a set of answers, before any rewrite.

`parse_all` is pure: a text in, a list of commands and rejections out. This records that list
for answers that cover the grammar - every verb family, the aliases, the two coordinate
spaces, quoting and escapes, the bullets and fences a model wraps lines in, and the lines
that have to be refused - so a rewrite can be checked against it rather than against what
someone believes the grammar says.
"""

import json
import pathlib
import sys
from typing import Any

sys.path.insert(0, "src")

from drishti.engine import commands as c

ANSWERS: list[tuple[str, str, dict[str, Any]]] = [
    ("plain say", 'say "hello there"', {}),
    ("say with escapes", 'say "a \\"quote\\" and a \\\\ slash"', {}),
    ("say with a newline escape", 'say "one\\ntwo"', {}),
    ("done", 'done "finished the task"', {}),
    ("note", 'note "remember this"', {}),
    ("task", 'task "the next thing"', {}),
    ("click", "click 100 200", {}),
    ("double", "double 100 200", {}),
    ("click with a button", "click 100 200 right", {}),
    ("drag", "drag 10 20 30 40", {}),
    ("a drag along a path", "drag 10 20 60 80 120 30", {}),
    ("a drag with an odd number of numbers", "drag 10 20 30", {}),
    ("a right click written as a verb", "rightclick 100 200", {}),
    ("a double click with a button", "double 100 200 right", {}),
    ("a chord", "press ctrl+shift+t", {}),
    ("scroll", "scroll 100 200 0 -300", {}),
    ("move", "move 5 6", {}),
    ("type", 'type "hello"', {}),
    ("type with return", 'type "hello"\npress return', {}),
    ("press", "press return", {}),
    ("hold", "hold mouse left", {}),
    ("release", "release mouse", {}),
    ("hold a key", "hold shift", {}),
    ("release all", "release all", {}),
    ("hold an unknown key", "hold frobnicate", {}),
    ("hold a mouse button that is not one", "hold mouse back", {}),
    ("release a mouse button", "release mouse right", {}),
    ("wait", "wait 500", {}),
    ("wait for a window", 'wait window "Save As"', {}),
    ("wait for some text", 'wait text "All changes saved"', {}),
    ("wait for a control to become enabled", "wait enabled #4", {}),
    ("wait for nothing in particular", "wait sideways 4", {}),
    ("run a command", 'run "git status"', {}),
    ("run in a directory", 'run "npm test" in "C:/work"', {}),
    ("run without quotes", "run git status", {}),
    ("read a file", 'read "C:/work/notes.txt"', {}),
    ("read the clipboard", "clipboard read", {}),
    ("a row into a sheet", 'sheet append "https://docs.google.com/spreadsheets/d/x" "A2" "one\\ttwo"', {}),
    ("a sheet line with no cell", 'sheet append "https://example.com/s" "one"', {}),
    ("text into a document", 'doc append "https://docs.google.com/document/d/x" "one"', {}),
    ("a doc line with no text", 'doc append "https://example.com/d"', {}),
    ("write the clipboard", 'clipboard write "hello"', {}),
    ("a clipboard verb that is not one", "clipboard wipe", {}),
    ("write a file", 'write "out.txt" "hello\\nthere"', {}),
    ("write without text", 'write "out.txt"', {}),
    ("open", 'open "Safari"', {}),
    ("inspect", "inspect 10 20 110 120", {}),
    ("highlight", "highlight 10 20 110 120", {}),
    ("copy", "copy 10 20 110 120", {}),
    ("point at", "point_at 10 20", {}),
    ("point", 'point "the button"', {}),
    ("draw a line", "line 10 20 110 120", {}),
    ("draw a box", "box 10 20 110 120", {}),
    ("draw a circle", "circle 10 20 30", {}),
    ("draw an arrow", "arrow 10 20 110 120", {}),
    ("draw a label", 'label 10 20 "here"', {}),
    ("an element press", "el_press #3", {}),
    ("an element type", 'el_type #3 "hi"', {}),
    ("an element focus", "el_focus #3", {}),
    ("an element point", "el_point #3", {}),
    ("an unknown verb", "teleport 1 2", {}),
    ("a missing argument", "click", {}),
    ("too few numbers", "drag 1 2 3", {}),
    ("a non-number", "click a b", {}),
    ("text too long", 'type "' + "x" * (c.MAX_TYPE_CHARS + 5) + '"', {}),
    ("a wait too long", f"wait {c.MAX_WAIT_MS + 1}", {}),
    ("a tiny copy", "copy 10 10 12 12", {}),
    ("a comment", "# not a command", {}),
    ("a slash comment", "// not a command", {}),
    ("prose", "I will click the button now.", {}),
    ("a bullet", "- click 100 200", {}),
    ("a numbered bullet", "1. click 100 200", {}),
    ("a fence", "```\nclick 100 200\n```", {}),
    ("smart quotes", 'say \u201chi\u201d', {}),
    ("an alias", "tap 100 200", {}),
    ("a grid click", "click 500 500", {"space": "norm1000", "width": 1280, "height": 800}),
    ("a grid drag", "drag 100 100 900 900", {"space": "norm1000", "width": 1280, "height": 800}),
    ("a click past the frame", "click 5000 5000", {"width": 1280, "height": 800}),
    ("a negative click", "click -5 -5", {"width": 1280, "height": 800}),
    ("task add", 'task add "buy milk"', {}),
    ("task add empty", 'task add ""', {}),
    ("task add unterminated", 'task add "open', {}),
    ("task activate", "task activate 12", {}),
    ("task done", 'task done "7"', {}),
    ("task activate a word", "task activate seven", {}),
    ("task with no operation", "task", {}),
    ("task with an unknown operation", "task pause 3", {}),
    ("ink a box", "ink box 10 20 110 120", {}),
    ("ink a circle", "ink circle 10 20 30", {}),
    ("ink a line", "ink line 10 20 110 120", {}),
    ("ink clear", "ink clear", {}),
    ("ink with no shape", "ink", {}),
    ("ink with a shape that is not one", "ink teleport 1 2", {}),
    ("ink a shape that is an alias", "ink rect 10 20 110 120", {}),
    ("ink capitalised with no shape", "Ink", {}),
    ("point #N with a bad label", "point #2 here", {}),
    ("type #N with a colon", 'type #2 : "x"', {}),
    ("type #N with empty text", 'type #2 ""', {}),
    ("hold with no key", "hold", {}),
    ("say with a colon", 'say : "hi"', {}),
    ("say with an unterminated quote", 'say "hi', {}),
    ("open a link that is refused", 'open "javascript:alert(1)"', {}),
    ("drag past the frame", "drag 10 20 5000 5000", {"width": 1280, "height": 800}),
    ("scroll past the frame", "scroll 5000 5000 0 -300", {"width": 1280, "height": 800}),
    ("inspect with no size", "inspect 10 20 0 5", {}),
    ("copy smaller than a slip", "copy 10 20 4 4", {}),
    ("copy starting outside the frame", "copy 5000 5000 100 100", {"width": 1280, "height": 800}),
    ("type #N with text past the limit", 'type #2 "' + "z" * (c.MAX_TYPE_CHARS + 5) + '"', {}),
    ("type #N with empty quoted text", 'type #2 ""', {}),
    ("point with a number too large to be a coordinate", "point 99999999999 1", {}),
    ("clear with arguments", "clear 10 20", {}),
    ("a grid circle", "circle 500 500 100", {"space": "norm1000", "width": 1280, "height": 800}),
    ("press with no key", "press", {}),
    ("press an unknown key", "press frobnicate", {}),
    ("wait with no time", "wait", {}),
    ("a line that does not start with a word", "123 abc", {}),
    ("a grid line refused on the grid", "click 5000 5000", {"space": "norm1000", "width": 1280, "height": 800}),
    ("a grid point that is a command", "point 500 500", {"space": "norm1000", "width": 1280, "height": 800}),
    ("point at a place", "point 10 20", {}),
    ("point at a place with a label", 'point 10 20 "here"', {}),
    ("point at a comma", "point 10,20", {}),
    ("point past the frame", "point 5000 5000", {"width": 1280, "height": 800}),
    ("point with one number", "point 10", {}),
    ("point with a bad label", 'point 10 20 here', {}),
    ("click with a count that is too high", "click 10 20 left x4", {"width": 1280, "height": 800}),
    ("click with two options", "click 10 20 right x2", {"width": 1280, "height": 800}),
    ("move past the frame", "move 5000 5000", {"width": 1280, "height": 800}),
    ("an empty type", 'type ""', {}),
    ("an empty open", 'open ""', {}),
    ("an open that is too long", 'open "' + "x" * (c.MAX_OPEN_CHARS + 5) + '"', {}),
    ("an empty point", 'point ""', {}),
    ("a point that is too long", 'point "' + "y" * (c.MAX_POINT_CHARS + 5) + '"', {}),
    ("a point with a control character", 'point "a\\u0007b"', {}),
    ("a call spelling", "click(100, 200)", {}),
    ("two lines", 'say "one"\nclick 100 200', {}),
    ("prose between lines", 'say "one"\nthen I will click\nclick 100 200', {}),
    ("an empty answer", "", {}),
    ("only prose", "Nothing to do here.", {}),
    ("a stroke", "stroke 10 20 30 40 50 60", {}),
    ("a long stroke", "stroke " + " ".join(["10 20"] * (c.MAX_STROKE_POINTS + 5)), {}),
]


def as_dict(parsed: Any) -> dict[str, Any]:
    if isinstance(parsed, c.Command):
        return {"kind": "command", "verb": parsed.verb, "args": parsed.args, "raw": parsed.raw,
                "index": parsed.index, "source": parsed.source}
    return {"kind": "rejected", "raw": parsed.raw, "reason": parsed.reason, "index": parsed.index}


cases = []
for name, text, options in ANSWERS:
    parsed = c.parse_all(text, **options)
    cases.append({"name": name, "text": text, "options": options,
                  "parsed": [as_dict(p) for p in parsed]})

class Table:
    """The element table the model was shown this turn: the shape the parser reads."""

    table = "t1"

    def __init__(self, rows: dict[int, dict]) -> None:
        self.rows = rows

    def get(self, n: int) -> dict | None:
        return self.rows.get(n)


ELEMENTS = Table({
    2: {"role": "button", "title": "Save", "enabled": True},
    3: {"role": "textfield", "title": "Search", "enabled": True},
    4: {"role": "button", "title": "Grey", "enabled": False},
})

ELEMENT_LINES = [
    "press #2", 'type #3 "hello"', "focus #2", 'point #2 "the button"', "press #9",
    "press #999999", "press #0", "press #", "el_press #2", 'el_type #2 "x"', "el_focus #2",
    "el_point #2", "click #2", "type #4", "Press #2",
    "press #2 right", "focus #2 extra", "point #2", "type #2 hello", "el_type #2 hello",
    "press #4", "focus #4", "point #4", "click #4", "type #3 \"" + "y" * 20 + "\"",
    "el_point #2 \"a label\"", "press #2 #3", "type #2",
]
element_cases = []
for line in ELEMENT_LINES:
    parsed = c.parse_line(line, index=0, elements=ELEMENTS)
    element_cases.append({"line": line, "parsed": None if parsed is None else as_dict(parsed)})
for line in ["press #2", 'type #2 "x"', "focus #2"]:
    parsed = c.parse_line(line, index=0, elements=None)
    element_cases.append({"line": line, "elements": None,
                          "parsed": None if parsed is None else as_dict(parsed)})
element_lines = element_cases

ELEMENT_SHAPES = [
    {"role": "button", "title": "Save", "enabled": True},
    {"role": "textfield", "title": "Search", "value": "hello", "enabled": True},
    {"role": "button", "title": "Grey", "enabled": False},
    {"role": "link", "label": "Home", "url": "https://example.test/home"},
    {"role": "button", "placeholder": "Search the web"},
    {"role": "statictext", "help": "a help string"},
    {"role": "dialog", "title": "Are you sure?", "id": "dlg-1"},
    {"role": "button"},
    {"title": "no role"},
    {},
]
element_helpers = [
    {
        "element": shape,
        "name": c.element_name(shape),
        "role": c.element_role(shape),
        "describe": c.element_describe(shape),
        "names": c.element_names(shape),
        "dialog": c.element_dialog(shape),
    }
    for shape in ELEMENT_SHAPES
]

QUOTED = [
    "",
    "plain",
    'with "quotes"',
    "back" + chr(92) + "slash",
    "two" + chr(10) + "lines",
    "tab" + chr(9) + "here",
    "caf\u00e9 \u2615",
    "already " + chr(92) + chr(92) + " escaped",
    "'single'",
]
quotes = [{"text": text, "quoted": c.quote(text)} for text in QUOTED]
long_name = {"role": "button", "title": "t" * 120}
describes = [
    {"element": long_name, "describe": c.element_describe(long_name)},
    {"element": {"role": "button", "ancestor": "a" * 120}, "describe": c.element_describe({"role": "button", "ancestor": "a" * 120})},
]
shape_lines = [
    {"line": line, "shaped": c._command_shaped(line)}
    for line in ["click", "click 1 2", 'say "hi"', "press #2", "I will click the button",
                 "Two words", "one", "", "   ", "2 apples", "a,b"]
]

STREAMS = [
    ("one line at a time", ["click 100 200\n", 'say "hi"\n'], {}),
    ("a line split across two chunks", ["click 100", " 200\n"], {}),
    ("a trailing line without a newline", ["click 100 200"], {}),
    ("a trailing line that is prose", ["then I clicked"], {}),
    ("a fence with a language tag", ["```text\n", "click 100 200\n", "```\n"], {}),
    ("a fence around a command", ["```\n", "click 100 200\n", "```\n"], {}),
    ("a fence split across chunks", ["``", "`\n", "click 100 200\n", "`", "``\n"], {}),
    ("prose between commands", ["hello there\n", "click 100 200\n", "and then\n"], {}),
    ("a refusal between commands", ["click a b\n", "click 100 200\n"], {}),
    ("a blank line", ["\n", "   \n", "click 100 200\n"], {}),
    ("the grid", ["click 500 500\n", "drag 100 100 900 900\n"], {"space": "norm1000", "width": 1280, "height": 800}),
    ("the grid without a frame", ["click 500 500\n"], {"space": "norm1000"}),
    ("an unknown space", ["click 1 2\n"], {"space": "inches"}),
]
stream_cases = []
for name, chunks, options in STREAMS:
    try:
        parser = c.LineParser(**options)
    except ValueError as exc:
        stream_cases.append({"name": name, "chunks": chunks, "options": options,
                             "error": f"{type(exc).__name__}: {exc}"})
        continue
    per_chunk = []
    for chunk in chunks:
        per_chunk.append([as_dict(p) for p in parser.feed(chunk)])
    flushed = [as_dict(p) for p in parser.flush()]
    stream_cases.append({"name": name, "chunks": chunks, "options": options,
                         "per_chunk": per_chunk, "flushed": flushed,
                         "prose": list(parser.prose), "count": parser.count,
                         "in_fence": parser.in_fence, "buffer": parser.buffer})

MODELS = [
    "gemini-4-neon", "models/gemini-4-neon", "vertex/gemini-pro", "qwen3-vl-8b",
    "qwen3-vl:32b", "Qwen3-VL-72B", "qwen2.5-vl-7b", "claude-3-7-sonnet", "gpt-5",
    "llama-4-maverick", "GEMINI-4-NEON", "gemini", "", "some-org/qwen3-vl-2b",
    "qwen3-vl-plus", "qwen3-vlx",
]
model_space_cases = [{"model": model, "space": c.model_space(model)} for model in MODELS]


class _Provider:
    def __init__(self, space: object = c.PIXELS) -> None:
        self.coordinate_space = space


spaces = []
for override in [None, "auto", c.PIXELS, c.NORM1000, "inches"]:
    for provider in [_Provider(c.PIXELS), _Provider(c.NORM1000), _Provider("nonsense"), object()]:
        try:
            spaces.append({"override": override, "provider": getattr(provider, "coordinate_space", None),
                           "space": c.coordinate_space(provider, override)})
        except ValueError as exc:
            spaces.append({"override": override, "provider": getattr(provider, "coordinate_space", None),
                           "error": f"{type(exc).__name__}: {exc}"})
space_cases = spaces

# Every command the recordings above produced, formatted and converted, so the two functions
# that write a line back out are pinned by the whole spread of verbs rather than by a list
# someone wrote by hand.
COMMAND_LINES = [
    "move 10 20", "double 10 20", "click 10 20", "click 10 20 right", "click 10 20 left x3",
    "drag 10 20 30 40", "scroll 10 20 0 -300", "inspect 10 20 100 200", "highlight 10 20 100 200",
    "copy 10 20 100 200", 'point_at 10 20', 'point_at 10 20 "here"', "circle 10 20 30",
    "arrow 10 20 30 40", 'say "hello"', 'done "finished"', "press return", "hold shift",
    "release all", "wait 500", 'open "Safari"', "el_press #2", "el_point #2", 'el_type #2 "hi"',
    "line 10 20 30 40", "box 10 20 30 40", 'label 10 20 "x"',
]
formats = []
for line in COMMAND_LINES:
    parsed = c.parse_line(line, index=0, elements=ELEMENTS, width=1280, height=800)
    if not isinstance(parsed, c.Command):
        formats.append({"line": line, "parsed": None})
        continue
    formats.append({
        "line": line,
        "parsed": as_dict(parsed),
        "formatted": c.format_command(parsed),
        "converted": as_dict(c.grid_to_frame(parsed, 1280, 800)),
        "converted_odd": as_dict(c.grid_to_frame(parsed, 1000, 500)),
    })
format_cases = formats

# The small helpers the reader is built from, recorded directly so a rewrite of one of them
# is checked against what it did rather than against the lines that happen to reach it.
cases_helpers = {}
cases_helpers["unquote"] = [
    {"text": text, "unquoted": c._unquote(text)}
    for text in ['"hello"', "'hello'", '"a \\"quote\\""', '"one\\ntwo"', '"tab\\there"',
                 '"back\\\\slash"', '"unknown \\q escape"', "unquoted", '"', '""', '  "padded"  ']
]
cases_helpers["unterminated"] = [
    {"text": text, "unterminated": c._unterminated_quote(text)}
    for text in ['"open', "'open", '"closed"', "'closed'", 'no quote', "", '"', '"a\\"b"',
                 '\\"escaped start']
]
cases_helpers["clean"] = [
    {"line": line, "cleaned": c._clean(line)}
    for line in ["click 10 20", "- click 10 20", "* click 10 20", "1. click 10 20", "1) click 10 20",
                 "> click 10 20", "`click 10 20`", "```click 10 20```", "click(10, 20)",
                 "  click 10 20  ", "\u201cquoted\u201d say", "click 10 20;", "\u2022 click 10 20"]
]
cases_helpers["nums"] = [
    {"tokens": tokens, "count": count, "numbers": c._nums(tokens, count)}
    for tokens, count in [(["10", "20"], 2), (["10"], 2), (["10", "20", "30"], 2), (["a", "20"], 2),
                          (["-5", "-6"], 2), (["10.5", "20.4"], 2), (["10.6", "20.5"], 2),
                          (["2147483647", "0"], 2), (["2147483648", "0"], 2),
                          (["-2147483648", "0"], 2), (["-2147483649", "0"], 2), ([], 1)]
]
cases_helpers["label"] = [
    {"tail": tail, "label": c._label(tail)}
    for tail in ["", "  ", '"a label"', "'single'", ': "after a colon"', "unquoted",
                 '"a" "b"', '"' + "x" * 200 + '"', '""']
]
cases_helpers["combo"] = [
    {"text": text, "combo": c.parse_combo(text)}
    for text in ["ctrl+a", "shift+tab", "cmd+shift+t", "return", "frobnicate", "", "ctrl+",
                 "ctrl++a", "alt+space"]
]

# The two properties on a command and the two helpers that read one, recorded because a
# rewrite of the module has to keep them exactly.
PROPERTIES = []
for line in ['click 10 20', 'el_press #2', 'el_type #2 "hi"', "point_at 10 20", 'say "hi"']:
    parsed = c.parse_line(line, index=3, elements=ELEMENTS, width=1280, height=800)
    if not isinstance(parsed, c.Command):
        PROPERTIES.append({"line": line, "parsed": None})
        continue
    converted = c.grid_to_frame(parsed, 1280, 800)
    PROPERTIES.append({
        "line": line,
        "summary": parsed.summary(),
        "as_written": parsed.as_written,
        "converted_summary": converted.summary() if isinstance(converted, c.Command) else None,
        "converted_as_written": converted.as_written if isinstance(converted, c.Command) else None,
        "element": c.command_element(parsed),
        "element_text": c.element_text(parsed),
        "describe": c.describe_command(parsed),
    })
properties = PROPERTIES

path = pathlib.Path("tests/corpus/commands_parse.json")
path.write_text(json.dumps({"answers": cases, "element_lines": element_lines,
                            "element_helpers": element_helpers, "quotes": quotes,
                            "describes": describes, "command_shaped": shape_lines,
                            "streams": stream_cases, "model_space": model_space_cases,
                            "coordinate_space": space_cases, "format": format_cases,
                            "helpers": cases_helpers, "properties": properties},
                           indent=0, default=str))
print(len(cases), len(element_lines), len(element_helpers), len(quotes), len(describes), len(shape_lines), len(stream_cases), len(model_space_cases), len(space_cases), len(format_cases), {k: len(v) for k, v in cases_helpers.items()}, len(properties))
