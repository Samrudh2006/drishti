"""A workflow file GitHub cannot parse fails every run at startup, with no jobs and no log.

The fault this file is for: #87 renamed a step in `windows-installer.yml` to carry the
reason it cannot pass on a hosted runner, and the reason has a colon in it. Unquoted, that
colon is a YAML mapping inside a string, so the whole file stopped parsing. Every run of
that workflow after it - a dispatch, a tag push - was created and then failed instantly
with zero jobs, and the API's message for a dispatch read like a permissions problem
rather than a syntax error. The tag that would have built and proved an installer never
built anything, and nothing on the push checks said so, because the workflow that would
have said it was the one that could not start.

What this checks: every `name:` value in every workflow is a string a YAML parser will
read as a string - quoted, or free of the `: ` that turns a plain scalar into a mapping.
What it does not check: that the rest of each file is valid YAML. A real parser is the
instrument for that, and this repository does not depend on one; this is the one fault
that has actually happened here, and it is cheap to keep out.
"""

from __future__ import annotations

import re
from pathlib import Path

WORKFLOWS = sorted((Path(__file__).resolve().parents[1] / ".github" / "workflows").glob("*.y*ml"))
NAME_LINE = re.compile(r"^\s*(?:-\s*)?name:\s*(?P<value>.*)$")


def test_every_name_is_a_string_a_parser_will_read_as_one() -> None:
    assert WORKFLOWS, "no workflow files found; this test would pass by finding nothing"
    offenders: list[str] = []
    for path in WORKFLOWS:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            match = NAME_LINE.match(line)
            if match is None:
                continue
            value = match.group("value").strip()
            if not value or value.startswith(('"', "'", "|", ">", "#")):
                continue
            if ": " in value or value.endswith(":"):
                offenders.append(f"{path.name}:{number}: {value}")
    assert not offenders, (
        "an unquoted colon in a name is a mapping, not a string, and the whole workflow "
        "file stops parsing: " + "; ".join(offenders)
    )
