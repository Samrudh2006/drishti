"""Writing a command back out must not change what it means.

`format_line` writes the line the client parses, so a command it cannot express
comes back as a different command - or as a refusal - the moment it is written
down. The fuzzer (fuzz/fuzz_parse_line.py) found the first case: a
bullet-stripped `-hold-` parsed as hold with the key `-`, formatted to `hold`,
and re-parsed as "hold needs KEY".

Two properties, because the formatter has two contracts:

- A draw line - what `format_line` documents itself as writing - comes back as
  the same verb with the same arguments.
- Anything else is not what the formatter claims to express, so the only
  requirement is that it fails loudly: the text it writes must never come back
  as a command with different arguments.
"""

from __future__ import annotations

import pytest

from drishti import draw
from drishti.engine.commands import Rejected, parse_line

W, H = 800, 600

# One accepted line per shape, with the arguments that make them interesting:
# quoted text, an id, a colour, an icon, a frame, a multi-point path.
DRAW_LINES = [
    "box 10 20 100 50",
    'box 10 20 100 50 "Sign here"',
    "highlight 0 0 200 100 keep",
    "circle 50 60 20",
    "ellipse 10 10 40 20 id=spot",
    "line 0 0 100 100 width=4",
    'arrow 10 10 90 90 "next" straight',
    "stroke 0 0 10 10 20 30 40 50",
    'step 1 100 100 "first"',
    'label 5 5 "tag" icon=star.fill',
    'card 200 200 "line one\\nline two" keep',
    'text 30 30 "plain text"',
    "pen 0 0 5 5 5 0 -5 5",
    "marker 10 10 20 0 speed=fast",
    "erase @spot",
    "erase 0 0 10 10",
    "clear",
    'answer "# Title\\n- one\\n- two"',
    'answer 10 10 "yes" color=#11223344',
    'box 10 20 100 50 "a, b"',
    'label 5 5 "say \\"hi\\""',
    'text 1 1 "caf\u00e9 \u4f60\u597d"',
    'answer "[link](https://example.com)"',
    "click 10 20",
]

# Commands the engine runs rather than the canvas draws. The formatter does not
# claim to write these; what it must never do is write them as something else.
ACTION_LINES = [
    "hold a",
    "hold shift",
    "release a",
    "press ctrl+c",
    "press minus",
    "wait 250",
    "scroll 100 200 0 3",
]


def accepted(line: str):
    """`line` as the parser read it, with the failure it produced if it did not."""
    parsed = parse_line(line, width=W, height=H)
    assert parsed is not None, f"{line!r} read as prose"
    assert not isinstance(parsed, Rejected), f"{line!r} was refused: {parsed.reason}"
    return parsed


@pytest.mark.parametrize("line", DRAW_LINES)
def test_a_draw_line_survives_being_written_back_out(line: str) -> None:
    parsed = accepted(line)
    written = draw.format_line(parsed)
    again = parse_line(written, width=W, height=H)
    assert not isinstance(again, Rejected), f"{line!r} -> {written!r} was refused: {again.reason}"
    assert again is not None, f"{line!r} -> {written!r} read as prose"
    assert (again.verb, again.args) == (parsed.verb, parsed.args), (
        f"{line!r} -> {written!r} came back as {again.verb} {again.args}, "
        f"not {parsed.verb} {parsed.args}"
    )


@pytest.mark.parametrize("line", ACTION_LINES)
def test_an_action_line_is_never_rewritten_into_a_different_command(line: str) -> None:
    parsed = accepted(line)
    written = draw.format_line(parsed)
    again = parse_line(written, width=W, height=H)
    if again is None or isinstance(again, Rejected):
        return  # a loud refusal is the honest outcome for a line it cannot write
    assert (again.verb, again.args) == (parsed.verb, parsed.args), (
        f"{line!r} -> {written!r} came back as {again.verb} {again.args}, "
        f"not {parsed.verb} {parsed.args}"
    )


@pytest.mark.parametrize("line", ["-hold-", "- hold -", "-wait-", "-press-"])
def test_a_bullet_stripped_dash_is_not_read_as_a_key(line: str) -> None:
    """A dash the stripper left behind must not become a key of its own."""
    parsed = parse_line(line, width=W, height=H)
    assert parsed is None or isinstance(parsed, Rejected), f"{line!r} was read as {parsed!r}"
