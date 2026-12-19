"""The command grammar's reading of a set of answers, replayed against what it gave before.

`parse_all` is pure, so this needs nothing but the text: scripts/record_commands_parse.py
recorded sixty answers through it, covering every verb family, the aliases, both coordinate
spaces, quoting and escapes, the bullets and fences a model wraps lines in, element
references, drawing, the limits the grammar enforces, and the lines that have to be refused
with a reason rather than dropped.

A command is compared with its verb, its arguments, the line it came from and the line the
model wrote when the grid was converted; a rejection with its reason. Both are compared
whole, so a rewrite that changes an argument name or a reason fails here.
"""

import json
import pathlib
from typing import Any

from drishti.engine import commands as c

CORPUS = pathlib.Path(__file__).with_name("corpus") / "commands_parse.json"


def load() -> dict[str, list[dict[str, Any]]]:
    return json.loads(CORPUS.read_text(encoding="utf-8"))


def as_dict(parsed: Any) -> dict[str, Any]:
    if isinstance(parsed, c.Command):
        return {"kind": "command", "verb": parsed.verb, "args": parsed.args, "raw": parsed.raw,
                "index": parsed.index, "source": parsed.source}
    return {"kind": "rejected", "raw": parsed.raw, "reason": parsed.reason, "index": parsed.index}


class Table:
    """The element table the model was shown this turn, as the parser reads it."""

    table = "t1"

    def __init__(self, rows: dict[int, dict[str, Any]]) -> None:
        self.rows = rows

    def get(self, n: int) -> dict[str, Any] | None:
        return self.rows.get(n)


ELEMENTS = Table({
    2: {"role": "button", "title": "Save", "enabled": True},
    3: {"role": "textfield", "title": "Search", "enabled": True},
    4: {"role": "button", "title": "Grey", "enabled": False},
})


def test_every_recorded_answer_reads_the_same_way() -> None:
    cases = load()["answers"]
    assert len(cases) == 140
    for case in cases:
        assert {
            "name": case["name"],
            "text": case["text"],
            "options": case["options"],
            "parsed": [as_dict(p) for p in c.parse_all(case["text"], **case["options"])],
        } == case, case["name"]


def test_the_element_lines_read_the_same_way() -> None:
    """`press #N` and its family, with a table this turn: ids, options, disabled rows."""
    data = load()["element_lines"]
    assert len(data) == 31
    for case in data:
        elements = None if case.get("elements", "table") is None else ELEMENTS
        parsed = c.parse_line(case["line"], index=0, elements=elements)
        expected = {"line": case["line"], "parsed": None if parsed is None else as_dict(parsed)}
        if "elements" in case:
            expected["elements"] = case["elements"]
        assert expected == case, case["line"]


def test_the_element_helpers_agree() -> None:
    """What an element is called, what role it has, and how it is described."""
    data = load()["element_helpers"]
    assert len(data) == 10
    for case in data:
        shape = case["element"]
        assert {
            "element": shape,
            "name": c.element_name(shape),
            "role": c.element_role(shape),
            "describe": c.element_describe(shape),
            "names": c.element_names(shape),
            "dialog": c.element_dialog(shape),
        } == case


def test_quoting_agrees() -> None:
    """What a quoted string becomes, including the order the escapes are applied in."""
    data = load()["quotes"]
    assert len(data) == 9
    for case in data:
        assert {"text": case["text"], "quoted": c.quote(case["text"])} == case


def test_a_long_element_name_is_capped() -> None:
    data = load()["describes"]
    assert len(data) == 2
    for case in data:
        assert {"element": case["element"], "describe": c.element_describe(case["element"])} == case


def test_what_counts_as_command_shaped_agrees() -> None:
    """The line that decides whether an unknown word is a sentence or a bad command."""
    data = load()["command_shaped"]
    assert len(data) == 11
    for case in data:
        assert {"line": case["line"], "shaped": c._command_shaped(case["line"])} == case


def test_a_bare_verb_is_refused_rather_than_dropped() -> None:
    """A known verb with no arguments is a bad command, not a sentence.

    Dropped silently, the line disappears and neither the model nor the user learns why;
    refused, the model gets something to correct and the log keeps a trace. Prose between
    commands is still dropped, because prose does not start with a verb from the table.
    """
    for line, reason in [("click", "click needs X Y"), ("move", "move needs X Y"),
                         ("double", "double needs X Y")]:
        parsed = c.parse_line(line, index=0)
        assert isinstance(parsed, c.Rejected), line
        assert parsed.reason == reason
    for line in ["I will click the button", "Nothing to do here."]:
        assert c.parse_line(line, index=0) is None


def test_arguments_that_are_not_numbers_are_refused_with_what_they_were() -> None:
    """A verb from the table with the wrong arguments says what it got, not only that it failed.

    The same rule as the bare verb: a line that starts with a verb from the table is an
    attempt, and an attempt that disappears teaches nobody anything. A capitalised sentence
    that happens to start with a verb is still prose, which is the rule the string verbs
    already use for "Type the query into the box".
    """
    parsed = c.parse_line("click a b", index=0)
    assert isinstance(parsed, c.Rejected), parsed
    assert parsed.reason == "click needs X Y as numbers, and got a b"
    moved = c.parse_line("move the mouse", index=0)
    assert isinstance(moved, c.Rejected), moved
    assert moved.reason == "move needs X Y as numbers, and got the mouse"
    for sentence in ["Move the mouse to the button", "Type the query into the box"]:
        assert c.parse_line(sentence, index=0) is None, sentence


def test_the_streaming_reader_answers_the_same_way() -> None:
    """The parser that reads the answer as it arrives, chunk by chunk.

    A command runs the moment its newline arrives and a half line is never run, which is
    what the fence handling, the buffer and the flush are for. Thirteen scripts pin it:
    chunks that split a line, a trailing line with and without a newline, a fence with a
    language tag and one around a command, a fence split across chunks, prose and a refusal
    between commands, blank lines, the grid, the grid without a frame size, and a space that
    does not exist.
    """
    data = load()["streams"]
    assert len(data) == 13
    for case in data:
        try:
            parser = c.LineParser(**case["options"])
        except ValueError as exc:
            assert case.get("error") == f"{type(exc).__name__}: {exc}", case["name"]
            continue
        assert "error" not in case, case["name"]
        per_chunk = [[as_dict(p) for p in parser.feed(chunk)] for chunk in case["chunks"]]
        assert {
            "name": case["name"], "chunks": case["chunks"], "options": case["options"],
            "per_chunk": per_chunk,
            "flushed": [as_dict(p) for p in parser.flush()],
            "prose": list(parser.prose), "count": parser.count,
            "in_fence": parser.in_fence, "buffer": parser.buffer,
        } == case, case["name"]


class _Provider:
    """A provider that says which space it writes in, and one that says nothing."""

    def __init__(self, space: object = c.PIXELS) -> None:
        self.coordinate_space = space


def test_which_models_write_on_the_grid_agrees() -> None:
    """The convention that decides a model's space before anything is read."""
    data = load()["model_space"]
    assert len(data) == 16
    for case in data:
        assert {"model": case["model"], "space": c.model_space(case["model"])} == case


def test_the_space_choice_agrees() -> None:
    """An override wins, then the provider's own, and a nonsense value is a pixel space."""
    data = load()["coordinate_space"]
    assert len(data) == 20
    providers = [_Provider(c.PIXELS), _Provider(c.NORM1000), _Provider("nonsense"), object()]
    index = 0
    for override in [None, "auto", c.PIXELS, c.NORM1000, "inches"]:
        for provider in providers:
            case = data[index]
            index += 1
            try:
                assert {"override": override, "provider": getattr(provider, "coordinate_space", None),
                        "space": c.coordinate_space(provider, override)} == case
            except ValueError as exc:
                assert {"override": override, "provider": getattr(provider, "coordinate_space", None),
                        "error": f"{type(exc).__name__}: {exc}"} == case


def test_a_command_written_back_out_agrees() -> None:
    """The canonical line for a command, and the same command on a frame's pixels.

    Both are what the gate, the log and the client see, so they are pinned across the whole
    spread of verbs: every point-taking verb, the click options, the rectangle verbs, the
    drawing verbs, the element verbs and the ones that only say something.
    """
    data = load()["format"]
    assert len(data) == 27
    for case in data:
        parsed = c.parse_line(case["line"], index=0, elements=ELEMENTS, width=1280, height=800)
        if "parsed" in case and case["parsed"] is None:
            assert not isinstance(parsed, c.Command), case["line"]
            continue
        assert isinstance(parsed, c.Command), case["line"]
        assert {
            "line": case["line"],
            "parsed": as_dict(parsed),
            "formatted": c.format_command(parsed),
            "converted": as_dict(c.grid_to_frame(parsed, 1280, 800)),
            "converted_odd": as_dict(c.grid_to_frame(parsed, 1000, 500)),
        } == case, case["line"]


def test_the_helpers_the_reader_is_built_from_agree() -> None:
    """Unquoting, the cut-off quote, the wrappers a model puts round a line, numbers, a label
    and a key combination, recorded directly rather than through the lines that reach them."""
    data = load()["helpers"]
    assert {key: len(value) for key, value in data.items()} == {
        "unquote": 11, "unterminated": 9, "clean": 13, "nums": 12, "label": 9, "combo": 9}
    for case in data["unquote"]:
        assert {"text": case["text"], "unquoted": c._unquote(case["text"])} == case
    for case in data["unterminated"]:
        assert {"text": case["text"], "unterminated": c._unterminated_quote(case["text"])} == case
    for case in data["clean"]:
        assert {"line": case["line"], "cleaned": c._clean(case["line"])} == case
    for case in data["nums"]:
        assert {"tokens": case["tokens"], "count": case["count"],
                "numbers": c._nums(case["tokens"], case["count"])} == case
    for case in data["label"]:
        assert {"tail": case["tail"], "label": c._label(case["tail"])} == case
    for case in data["combo"]:
        assert {"text": case["text"], "combo": c.parse_combo(case["text"])} == case


def test_the_properties_and_the_element_readers_agree() -> None:
    """What a command says about itself, and what the two element readers find in it."""
    data = load()["properties"]
    assert len(data) == 5
    for case in data:
        parsed = c.parse_line(case["line"], index=3, elements=ELEMENTS, width=1280, height=800)
        if "parsed" in case and case["parsed"] is None:
            assert not isinstance(parsed, c.Command), case["line"]
            continue
        assert isinstance(parsed, c.Command), case["line"]
        converted = c.grid_to_frame(parsed, 1280, 800)
        assert {
            "line": case["line"],
            "summary": parsed.summary(),
            "as_written": parsed.as_written,
            "converted_summary": converted.summary() if isinstance(converted, c.Command) else None,
            "converted_as_written": converted.as_written if isinstance(converted, c.Command) else None,
            "element": c.command_element(parsed),
            "element_text": c.element_text(parsed),
            "describe": c.describe_command(parsed),
        } == case, case["line"]
