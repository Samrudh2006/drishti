#!/usr/bin/env python3
"""Fuzz the command grammar: the one place a model's words become actions.

`parse_line` is the boundary between text a model wrote and a drawing command
the client runs, so it is the entry point that has to survive arbitrary input.
The properties below are the contract, not the implementation:

1. It never raises. Every string is a command, a `Rejected` with a reason, or
   `None` for prose - and a model can produce any of the three at any time.
2. A command it accepts formats back to text that parses to the same verb, so a
   line the client accepted cannot be rewritten into something else.
3. A `Rejected` always carries a non-empty reason, because that reason is what
   the person whose command was refused is shown.

Run it locally with `python fuzz/fuzz_parse_line.py`, or let ClusterFuzzLite
build and run it in CI (see .clusterfuzzlite and .github/workflows/fuzz.yml).
"""

from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

import atheris  # noqa: E402

from drishti import draw  # noqa: E402
from drishti.engine.commands import VERBS, Rejected, parse_line  # noqa: E402

MAX_LINE = 4096


def TestOneInput(data: bytes) -> None:  # noqa: N802 - the name atheris documents
    fdp = atheris.FuzzedDataProvider(data)
    line = fdp.ConsumeUnicodeNoSurrogates(MAX_LINE)
    width = fdp.ConsumeIntInRange(1, 8192)
    height = fdp.ConsumeIntInRange(1, 8192)

    parsed = parse_line(line, width=width, height=height)
    if parsed is None:
        return
    if isinstance(parsed, Rejected):
        assert parsed.reason, f"refused with no reason: {line!r}"
        return

    assert parsed.verb in VERBS, f"accepted a verb outside the grammar: {parsed.verb!r} from {line!r}"
    formatted = draw.format_line(parsed)
    again = parse_line(formatted, width=width, height=height)
    assert not isinstance(again, Rejected), (
        f"rejected its own output: {line!r} -> {formatted!r} ({again.reason})"
    )
    assert again is not None, f"its own output read as prose: {line!r} -> {formatted!r}"
    assert again.verb == parsed.verb, f"verb changed on the round trip: {line!r} -> {formatted!r}"


def main() -> None:
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
